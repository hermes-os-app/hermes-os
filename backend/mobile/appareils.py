"""Appareils appariés et leurs jetons (§9.3b Lot A).

## Pourquoi pas le jeton d'API

`~/.config/hermes-os/api_token` ouvre **toute** l'API, sans portée, et ne
se révoque qu'en le changeant pour tout le monde — Cockpit compris. Le
mettre dans un téléphone, c'est mettre la machine entière dans une poche
qu'on peut perdre. Un appareil reçoit donc ses propres jetons :

* un **jeton d'accès** (`hmd_…`), court (une heure), qui porte les portées
  de l'appareil — la matrice (`matrice.py`) dit ce qu'elles ouvrent ;
* un **jeton de rafraîchissement** (`hmr_…`), long (trente jours), qui ne
  sert qu'à obtenir le suivant et **tourne à chaque usage**. Présenter un
  jeton de rafraîchissement déjà consommé, c'est qu'il a été copié : on
  révoque l'appareil plutôt que de deviner lequel des deux est légitime.

Seules leurs empreintes SHA-256 sont stockées. Une base volée ne donne
aucun jeton utilisable ; un jeton aléatoire de 256 bits n'a pas besoin
d'un hachage lent.

## L'appariement

Le Cockpit (jeton d'API, donc l'opérateur devant sa machine) demande un
code. Le code vit cinq minutes, ne sert qu'une fois, et porte les portées
que l'opérateur a choisies : le téléphone ne choisit pas les siennes. Les
codes restent en mémoire — un redémarrage les annule, ce qui ne coûte
qu'un nouveau QR.

Les échecs d'appariement sont comptés : au-delà de `ECHECS_MAX` en une
minute, `/pair` refuse tout pendant une minute. Huit caractères sur un
alphabet de 32 laissent 10¹² codes pour cinq minutes de vie ; le
plafond rend la force brute inutile même si la porte est exposée.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

PORTEES: tuple[str, ...] = (
    "chat", "missions", "autonomous", "benchmarks", "runtime_read", "approvals", "complet", "foyer",
)

#: « complet » ouvre le Cockpit entier par la porte complète (`porte_complete.py`) : le serveur du Cockpit ajoute
#: lui-même le jeton d'API, donc cette portée vaut la machine entière. Elle ne s'accorde jamais d'office — ni par un
#: code d'appariement par défaut, ni par un appareil qui la demande : l'opérateur la pose, appareil par appareil.
PORTEE_COMPLET = "complet"
#: Le téléphone d'un proche (2026-12-26) : agenda, repas et courses, rien d'autre. Toujours seule : ni conversation, ni machine, ni rappels personnels.
PORTEE_FOYER = "foyer"
PORTEES_DEFAUT: tuple[str, ...] = tuple(p for p in PORTEES if p not in (PORTEE_COMPLET, PORTEE_FOYER))

PREFIXE_ACCES = "hmd_"
PREFIXE_RAFRAICHISSEMENT = "hmr_"

DUREE_ACCES_S = 3600.0
#: Compté depuis le dernier usage. 30 jours perdaient l'application du téléphone sans prévenir (6 décembre 2026) ; la durée
#: est passée à 90 jours, avec un avis 7 jours puis la veille (`notifications.avertir_des_expirations`).
DUREE_RAFRAICHISSEMENT_S = 90 * 86400.0
DUREE_CODE_S = 300.0
ECHECS_MAX = 10
#: Le nom que se donne le Cockpit (`mode-jarvis.tsx`) : un seul à la fois.
NOM_DU_PC = "Ce PC"
FENETRE_ECHECS_S = 60.0

# Sans 0/O, 1/I/L : le code se recopie à la main quand la caméra refuse.
_ALPHABET_CODE = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


class ErreurAppariement(Exception):
    """Refus lisible par l'opérateur — jamais un détail qui aiderait à deviner."""


def _empreinte(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


@dataclass(frozen=True)
class Appareil:
    id: str
    nom: str
    portees: tuple[str, ...]
    cree_a: float
    vu_a: Optional[float] = None
    revoque_a: Optional[float] = None
    expire_a: Optional[float] = None

    @property
    def actif(self) -> bool:
        return self.revoque_a is None

    @property
    def expire(self) -> bool:
        """Ni révoqué ni utilisable : son jeton est mort, il faut le réappairer. Compté à part (2026-12-23 : « 6 téléphones
        appariés » pour un seul encore valide)."""
        return self.actif and (self.expire_a or 0.0) <= time.time()

    def as_dict(self) -> dict:
        d = asdict(self)
        d["portees"] = list(self.portees)
        d["actif"] = self.actif
        d["expire"] = self.expire
        return d


@dataclass(frozen=True)
class Identifiants:
    device_id: str
    access_token: str
    refresh_token: str
    scopes: tuple[str, ...]
    access_expires_at: float

    def as_dict(self) -> dict:
        return {"device_id": self.device_id, "access_token": self.access_token,
                "refresh_token": self.refresh_token, "scopes": list(self.scopes),
                "access_expires_at": self.access_expires_at,
                "token_type": "Bearer"}


@dataclass
class _Code:
    portees: tuple[str, ...]
    expire_a: float


@dataclass
class _Compteur:
    echecs: list[float] = field(default_factory=list)


def valider_portees(portees: Iterable[str]) -> tuple[str, ...]:
    demandees = tuple(dict.fromkeys(p.strip() for p in portees if p and p.strip()))
    inconnues = [p for p in demandees if p not in PORTEES]
    if inconnues:
        raise ValueError(f"portée(s) inconnue(s) : {', '.join(inconnues)}")
    if not demandees:
        raise ValueError("au moins une portée est requise")
    if PORTEE_FOYER in demandees and len(demandees) > 1:
        raise ValueError("le téléphone d'un proche ne reçoit que l'agenda, les repas et les courses")
    return demandees


class RegistreAppareils:
    def __init__(self, chemin: Path, *, horloge: Callable[[], float] = time.time):
        self._chemin = Path(chemin)
        self._chemin.parent.mkdir(parents=True, exist_ok=True)
        self._horloge = horloge
        self._lock = threading.Lock()
        self._codes: dict[str, _Code] = {}
        self._echecs = _Compteur()
        with self._connexion() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS appareils (
                    id TEXT PRIMARY KEY,
                    nom TEXT NOT NULL,
                    portees TEXT NOT NULL,
                    cree_a REAL NOT NULL,
                    vu_a REAL,
                    revoque_a REAL,
                    acces_empreinte TEXT,
                    acces_expire_a REAL,
                    rafraichissement_empreinte TEXT,
                    rafraichissement_expire_a REAL
                );
                -- Les jetons de rafraîchissement déjà tournés : un retour de
                -- l'un d'eux signe une copie (voir le module).
                CREATE TABLE IF NOT EXISTS rafraichissements_consommes (
                    empreinte TEXT PRIMARY KEY,
                    appareil_id TEXT NOT NULL,
                    consomme_a REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_acces ON appareils(acces_empreinte);
                CREATE INDEX IF NOT EXISTS idx_rafr ON appareils(rafraichissement_empreinte);
                -- Un abonnement Web Push par appareil (§9.3b, notifications).
                -- L'`endpoint` est l'URL du service du navigateur (FCM, Mozilla
                -- autopush…) ; `p256dh`/`auth` sont les clés publiques que le
                -- navigateur a générées, nécessaires pour chiffrer un message
                -- (RFC 8291). Rien ici n'identifie l'opérateur : seul son
                -- navigateur sait déchiffrer.
                CREATE TABLE IF NOT EXISTS push_abonnements (
                    appareil_id TEXT PRIMARY KEY REFERENCES appareils(id),
                    endpoint TEXT NOT NULL,
                    p256dh TEXT NOT NULL,
                    auth TEXT NOT NULL,
                    cree_a REAL NOT NULL
                );
                -- La clé publique du téléphone sur la liaison sans compte (`liaison.py`) : elle ouvre le chemin, pas la session.
                CREATE TABLE IF NOT EXISTS liaisons (
                    appareil_id TEXT PRIMARY KEY REFERENCES appareils(id),
                    cle TEXT NOT NULL
                );
            """)
        try:
            self._chemin.chmod(0o600)
        except OSError:
            pass

    @contextlib.contextmanager
    def _connexion(self) -> Iterator[sqlite3.Connection]:
        # Autocommit, et fermée à la sortie : `with sqlite3.connect()` seul
        # valide la transaction mais laisse la connexion ouverte.
        c = sqlite3.connect(self._chemin, timeout=5.0, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    # ── Codes d'appariement ────────────────────────────────────────────

    def creer_code(self, portees: Iterable[str] = PORTEES_DEFAUT, duree: float = DUREE_CODE_S) -> dict:
        portees = valider_portees(portees)
        code = "".join(secrets.choice(_ALPHABET_CODE) for _ in range(8))
        maintenant = self._horloge()
        with self._lock:
            self._codes = {k: v for k, v in self._codes.items() if v.expire_a > maintenant}
            self._codes[code] = _Code(portees=portees, expire_a=maintenant + duree)
        return {"code": code, "scopes": list(portees),
                "expires_at": maintenant + duree}

    def apparier(self, code: str, nom: str) -> Identifiants:
        maintenant = self._horloge()
        code = (code or "").strip().upper().replace("-", "").replace(" ", "")
        with self._lock:
            self._echecs.echecs = [t for t in self._echecs.echecs
                                   if t > maintenant - FENETRE_ECHECS_S]
            if len(self._echecs.echecs) >= ECHECS_MAX:
                raise ErreurAppariement("trop d'essais, réessayer dans une minute")
            entree = self._codes.pop(code, None)
            if entree is None or entree.expire_a <= maintenant:
                self._echecs.echecs.append(maintenant)
                raise ErreurAppariement("code inconnu, expiré ou déjà utilisé")
        nom = (nom or "").strip()[:64] or "Téléphone"
        appareil_id = uuid.uuid4().hex
        with self._connexion() as c:
            if nom == NOM_DU_PC:
                # Le Cockpit réappaire ce navigateur quand son jeton est mort : quatre « Ce PC » restaient dans la liste.
                for l in c.execute("SELECT id FROM appareils WHERE nom = ? AND revoque_a IS NULL", (nom,)).fetchall():
                    self._revoquer(c, l["id"], maintenant)
            c.execute("INSERT INTO appareils (id, nom, portees, cree_a) VALUES (?, ?, ?, ?)",
                      (appareil_id, nom, ",".join(entree.portees), maintenant))
        return self._emettre(appareil_id, entree.portees)

    def code_en_cours(self) -> bool:
        maintenant = self._horloge()
        with self._lock:
            return any(c.expire_a > maintenant for c in self._codes.values())

    def code_valable(self, code: str) -> bool:
        with self._lock:
            c = self._codes.get(code)
            return c is not None and c.expire_a > self._horloge()

    # ── Liaison sans compte ────────────────────────────────────────────

    def lier(self, appareil_id: str, cle: str) -> None:
        with self._lock, self._connexion() as c:
            # Un QR scanné une seconde fois par le même téléphone : son ancien appairage n'a plus personne derrière.
            for l in c.execute("SELECT appareil_id FROM liaisons WHERE cle = ? AND appareil_id <> ?", (cle, appareil_id)).fetchall():
                self._revoquer(c, l["appareil_id"], self._horloge())
            c.execute("INSERT OR REPLACE INTO liaisons (appareil_id, cle) VALUES (?, ?)", (appareil_id, cle))

    def liaison_connue(self, cle: str) -> bool:
        with self._connexion() as c:
            return c.execute("SELECT 1 FROM liaisons l JOIN appareils a ON a.id = l.appareil_id WHERE l.cle = ? AND a.revoque_a IS NULL",
                             (cle,)).fetchone() is not None

    def cle_de_liaison(self, appareil_id: str) -> str:
        with self._connexion() as c:
            ligne = c.execute("SELECT cle FROM liaisons WHERE appareil_id = ?", (appareil_id,)).fetchone()
        return ligne["cle"] if ligne else ""

    # ── Jetons ─────────────────────────────────────────────────────────

    def _emettre(self, appareil_id: str, portees: tuple[str, ...]) -> Identifiants:
        maintenant = self._horloge()
        acces = PREFIXE_ACCES + secrets.token_urlsafe(32)
        rafr = PREFIXE_RAFRAICHISSEMENT + secrets.token_urlsafe(32)
        with self._connexion() as c:
            c.execute("""UPDATE appareils SET acces_empreinte = ?, acces_expire_a = ?,
                         rafraichissement_empreinte = ?, rafraichissement_expire_a = ?,
                         vu_a = ? WHERE id = ?""",
                      (_empreinte(acces), maintenant + DUREE_ACCES_S, _empreinte(rafr),
                       maintenant + DUREE_RAFRAICHISSEMENT_S, maintenant, appareil_id))
        return Identifiants(appareil_id, acces, rafr, portees, maintenant + DUREE_ACCES_S)

    def rafraichir(self, jeton: str) -> Identifiants:
        if not (jeton or "").startswith(PREFIXE_RAFRAICHISSEMENT):
            raise ErreurAppariement("jeton de rafraîchissement invalide")
        empreinte = _empreinte(jeton)
        maintenant = self._horloge()
        with self._lock, self._connexion() as c:
            ligne = c.execute("SELECT * FROM appareils WHERE rafraichissement_empreinte = ?",
                              (empreinte,)).fetchone()
            if ligne is None:
                deja = c.execute("SELECT appareil_id FROM rafraichissements_consommes "
                                 "WHERE empreinte = ?", (empreinte,)).fetchone()
                if deja is not None:
                    # Un jeton déjà tourné revient : quelqu'un d'autre l'a eu.
                    self._revoquer(c, deja["appareil_id"], maintenant)
                    raise ErreurAppariement(
                        "jeton de rafraîchissement réutilisé : appareil révoqué")
                raise ErreurAppariement("jeton de rafraîchissement invalide")
            if ligne["revoque_a"] is not None:
                raise ErreurAppariement("appareil révoqué")
            if (ligne["rafraichissement_expire_a"] or 0) <= maintenant:
                raise ErreurAppariement("jeton de rafraîchissement expiré, apparier à nouveau")
            c.execute("INSERT OR IGNORE INTO rafraichissements_consommes VALUES (?, ?, ?)",
                      (empreinte, ligne["id"], maintenant))
        return self._emettre(ligne["id"], tuple(ligne["portees"].split(",")))

    def authentifier(self, jeton: str) -> Optional[Appareil]:
        """L'appareil d'un jeton d'accès valide, ou `None`. Ne lève jamais :
        c'est la garde qui décide quoi répondre."""
        if not (jeton or "").startswith(PREFIXE_ACCES):
            return None
        empreinte = _empreinte(jeton)
        maintenant = self._horloge()
        with self._connexion() as c:
            ligne = c.execute("SELECT * FROM appareils WHERE acces_empreinte = ?",
                              (empreinte,)).fetchone()
            if ligne is None or ligne["revoque_a"] is not None:
                return None
            # `compare_digest` après l'index : la recherche par empreinte ne
            # fuit rien d'exploitable (SHA-256 d'un secret de 256 bits),
            # mais l'égalité finale reste à temps constant par principe.
            if not hmac.compare_digest(ligne["acces_empreinte"], empreinte):
                return None
            if (ligne["acces_expire_a"] or 0) <= maintenant:
                return None
            # `vu_a` à la minute : une écriture par requête, sur un flux de
            # jetons, ne dirait rien de plus à l'opérateur.
            if (ligne["vu_a"] or 0) < maintenant - 60:
                c.execute("UPDATE appareils SET vu_a = ? WHERE id = ?", (maintenant, ligne["id"]))
        return self._appareil(ligne)

    # ── Gestion ────────────────────────────────────────────────────────

    def regler_portee(self, appareil_id: str, portee: str, accordee: bool) -> Optional[Appareil]:
        """Accorde ou retire une portée à un appareil déjà apparié (sans le réapparier). `None` : appareil inconnu
        ou révoqué. Le jeton déjà émis en profite tout de suite : `authentifier` relit les portées en base."""
        valider_portees([portee])
        with self._lock, self._connexion() as c:
            ligne = c.execute("SELECT * FROM appareils WHERE id = ?", (appareil_id,)).fetchone()
            if ligne is None or ligne["revoque_a"] is not None:
                return None
            actuelles = [p for p in ligne["portees"].split(",") if p]
            voulues = [p for p in actuelles if p != portee] + ([portee] if accordee else [])
            if not voulues:
                raise ValueError("au moins une portée est requise")
            valider_portees(voulues)
            c.execute("UPDATE appareils SET portees = ? WHERE id = ?", (",".join(voulues), appareil_id))
            ligne = c.execute("SELECT * FROM appareils WHERE id = ?", (appareil_id,)).fetchone()
        return self._appareil(ligne)

    @staticmethod
    def _appareil(ligne: sqlite3.Row) -> Appareil:
        return Appareil(id=ligne["id"], nom=ligne["nom"],
                        portees=tuple(p for p in ligne["portees"].split(",") if p),
                        cree_a=ligne["cree_a"], vu_a=ligne["vu_a"],
                        revoque_a=ligne["revoque_a"],
                        expire_a=ligne["rafraichissement_expire_a"])

    def lister(self) -> list[Appareil]:
        with self._connexion() as c:
            lignes = c.execute("SELECT * FROM appareils ORDER BY cree_a DESC").fetchall()
        return [self._appareil(l) for l in lignes]

    def obtenir(self, appareil_id: str) -> Optional[Appareil]:
        with self._connexion() as c:
            ligne = c.execute("SELECT * FROM appareils WHERE id = ?", (appareil_id,)).fetchone()
        return self._appareil(ligne) if ligne else None

    def _revoquer(self, c: sqlite3.Connection, appareil_id: str, maintenant: float) -> bool:
        # Les empreintes sont effacées, pas seulement l'horodatage posé : un
        # jeton d'accès encore dans sa première heure cesse de valoir à
        # l'instant, sans attendre son expiration.
        cur = c.execute("""UPDATE appareils SET revoque_a = ?, acces_empreinte = NULL,
                           rafraichissement_empreinte = NULL
                           WHERE id = ? AND revoque_a IS NULL""", (maintenant, appareil_id))
        # Un appareil révoqué ne doit plus recevoir de notification : la clé
        # de chiffrement qu'il avait donnée n'a plus d'opérateur derrière.
        c.execute("DELETE FROM push_abonnements WHERE appareil_id = ?", (appareil_id,))
        return cur.rowcount > 0

    def revoquer(self, appareil_id: str) -> bool:
        with self._lock, self._connexion() as c:
            return self._revoquer(c, appareil_id, self._horloge())

    # ── Abonnements Web Push ───────────────────────────────────────────

    def enregistrer_push(self, appareil_id: str, endpoint: str, p256dh: str, auth: str) -> None:
        """Un appareil n'a qu'un seul abonnement : un second `subscribe`
        (nouvel enregistrement du navigateur, réinstallation) remplace le
        premier plutôt que de s'y ajouter."""
        with self._connexion() as c:
            c.execute("""INSERT INTO push_abonnements (appareil_id, endpoint, p256dh, auth, cree_a)
                         VALUES (?, ?, ?, ?, ?)
                         ON CONFLICT(appareil_id) DO UPDATE SET
                           endpoint = excluded.endpoint, p256dh = excluded.p256dh,
                           auth = excluded.auth, cree_a = excluded.cree_a""",
                      (appareil_id, endpoint, p256dh, auth, self._horloge()))

    def retirer_push(self, appareil_id: str) -> None:
        with self._connexion() as c:
            c.execute("DELETE FROM push_abonnements WHERE appareil_id = ?", (appareil_id,))

    def abonnes_push(self) -> list[tuple[Appareil, dict]]:
        """Chaque appareil actif qui a un abonnement, avec l'objet
        `subscription_info` tel que `pywebpush` l'attend."""
        with self._connexion() as c:
            lignes = c.execute("""
                SELECT a.*, p.endpoint, p.p256dh, p.auth FROM appareils a
                JOIN push_abonnements p ON p.appareil_id = a.id
                WHERE a.revoque_a IS NULL""").fetchall()
        return [(self._appareil(l), {"endpoint": l["endpoint"],
                                      "keys": {"p256dh": l["p256dh"], "auth": l["auth"]}})
                for l in lignes]


_registre: Optional[RegistreAppareils] = None
_registre_lock = threading.Lock()


def registre() -> RegistreAppareils:
    global _registre
    with _registre_lock:
        if _registre is None:
            from backend.core import etat

            _registre = RegistreAppareils(etat.chemin("mobile", "appareils.db"))
        return _registre


def remplacer_registre(nouveau: Optional[RegistreAppareils]) -> None:
    """Pour les tests : un registre sur un fichier temporaire."""
    global _registre
    with _registre_lock:
        _registre = nouveau
