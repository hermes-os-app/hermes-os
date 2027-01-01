"""L'orchestrateur d'un travail : il tient l'état, il n'écrit ni code ni verdict.

Même partage des rôles que ZazenCodes : l'orchestrateur est le seul à écrire
l'état du travail ; chaque rôle produit sa sortie ; les revues d'un cycle
sont lancées ensemble et **toutes** attendues ; le constructeur est repris au
plus `max_reprises` fois. Adapté à Hermes OS :

- chaque rôle est une **mission** exécutée par Hermes Agent sur le moteur
  partagé (`ExecuteurDeRole`) — l'orchestrateur n'appelle jamais un modèle ;
- l'exécution réelle des revues « parallèles » reste soumise aux baux et au
  `ResourceManager` : lancées ensemble, elles se sérialisent si la carte
  n'en porte qu'une ;
- les preuves viennent du disque (vérification de mission), la décision du
  Quality Gate déterministe, l'approbation d'Aegis.

Un arrêt (`_Arret`) porte toujours son état et sa raison : une attente de
ressource ou d'information n'est jamais présentée comme un échec du modèle.
"""
from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Protocol

from backend.factory import activite as activite_mesuree
from backend.factory import changements as mesure_changements
from backend.factory import acceptation, analyse_statique, apprentissage, atelier, delais, pilotage, essai_reel, lecons, strategies, readme, carte, conduite, consignes, gabarit, garde_regression, lancement, pieges, contexte, porte_qualite, recettes, revues
from backend.factory.etats import PAUSABLES, TERMINAUX, Etat
from backend.factory.evenements import publier
from backend.factory.roles import ROLES_DE_CADRAGE, Registre, Role, registre as registre_par_defaut
from backend.factory.store import StoreFactory

logger = logging.getLogger(__name__)

#: Fichiers de conventions lus pour le contexte (premier trouvé, tronqué
#: proprement à une limite de section : c'est un segment facultatif).
CONVENTIONS = ("AGENTS.md", "CLAUDE.md", "CONVENTIONS.md", "CONTRIBUTING.md")
CONVENTIONS_MAX = 4000
#: Part de la fenêtre au-delà de laquelle (socle de l'agent + prompt) un rôle passe sur la variante de fenêtre double.
SEUIL_BASCULE = 0.6
#: Réparations d'un incrément tant que des tests d'acceptation restent rouges : la sortie du test dit quoi corriger, et
#: chaque essai se mesure. Sans tests, une seule (Factory v2 : deux échecs arrêtent le travail).
REPARATIONS_MAX = 3
#: Une tâche : arbitrage sur la mesure, puis un second si une réparation conclut sans faire baisser les rouges.
ARBITRAGES_MAX = 2
#: Part de tests verts au-delà de laquelle un incrément inachevé laisse la construction continuer : les tests rouges
#: reviennent à la vérification finale, sur un code plus complet. En dessous, le socle est cassé et le travail s'arrête.
PART_VERTE_MIN = 0.6


def _modeles_vus_par_le_relais(tid: str, rid: str, depuis: float) -> str:
    """Les modèles qui ont réellement servi ce rôle, d'après la télémétrie du relais, quand la mission ne les a pas
    rapportés. Banc du 2026-11-06 au 07 : 11 interventions terminées sans modèle enregistré (m4 v3p : 4 sur un seul
    travail), donc impossibles à attribuer en comparant des modèles. Vide si le relais n'a rien vu."""
    try:
        from backend.factory import telemetrie

        vus = [a["modele"] for a in telemetrie.appels(depuis=depuis, travail=tid) if a["role"] == rid and a["modele"]]
    except Exception:  # noqa: BLE001 — une trace manquante ne bloque pas un rôle
        return ""
    return ", ".join(dict.fromkeys(vus))


@dataclass
class DemandeRole:
    travail_id: str
    cycle: int
    role: Role
    prompt: str
    workspace: str
    projet_id: str
    titre: str
    #: Portée de la session ACP : un travail × un rôle (le constructeur et sa
    #: réparation partagent la leur ; chaque relecteur a la sienne).
    portee_session: str
    #: Tâches du plan (constructeur seulement) : une mission à plusieurs nœuds.
    taches: list[dict[str, Any]] = field(default_factory=list)
    #: Le modèle que la Factory impose à cette intervention, quand elle diffère de celui du rôle
    #: (`modeles.VARIANTE_LONGUE` : le prompt ne tient pas dans sa fenêtre). Vide : celui du rôle.
    modele: str = ""
    #: Une seule tâche du plan, construite à part (`_construire_par_tache`) : sa propre session d'agent, comme chaque
    #: nœud d'un plan à plusieurs tâches.
    par_tache: bool = False
    #: Délai imposé par l'appelant (les sous-agents de Jarvis), sinon celui du rôle.
    delai_s: int = 0
    #: Les tests d'acceptation que cet incrément doit rendre verts : leur passage est sa porte de fin.
    acceptation: list[str] = field(default_factory=list)


@dataclass
class ResultatRole:
    #: termine | erreur | bloque
    statut: str
    sortie: str = ""
    mission_id: str = ""
    modele: str = ""
    #: Le modèle que la Factory a demandé pour ce rôle ; `modele` est celui qui
    #: l'a servi. Les deux se comparent — jamais l'un pour l'autre.
    modele_demande: str = ""
    verification: Optional[dict] = None
    erreur: str = ""
    #: Raison typée quand `statut == "bloque"` (ressource, approbation…).
    raison_blocage: str = ""
    approbation_id: str = ""


class ExecuteurDeRole(Protocol):
    async def executer(self, demande: DemandeRole) -> ResultatRole: ...

    async def annuler(self, mission_id: str) -> None: ...


class _Arret(Exception):
    def __init__(self, vers: Etat, raison: str, detail: str = "") -> None:
        super().__init__(f"{vers.value} ({raison}) {detail}")
        self.vers, self.raison, self.detail = vers, raison, detail


#: Les trois rôles du cadrage partagent une session : le plan et les tests partent de ce que le spécifieur a déjà lu, au lieu de
#: payer chacun le démarrage de l'agent et la relecture du workspace (banc du 2026-11-06 : 1 à 5 min par rôle, avant tout travail).
CADRAGE = ROLES_DE_CADRAGE


def _part_verte(mesure: dict[str, Any]) -> float:
    return mesure.get("verts", 0) / max(1, mesure.get("verts", 0) + mesure.get("rouges", 0))


def _sur_depot_existant(workspace: str) -> bool:
    """Un travail sur dépôt existant tourne dans `.hermes/worktrees/` (A4) : ses leçons sont celles du projet."""
    from pathlib import Path

    p = Path(workspace)
    return p.parent.name == "worktrees" and p.parent.parent.name == ".hermes"


def _portee(tid: str, role: str) -> str:
    # La réparation reprend la session du constructeur (MAX_RESUMES de
    # ZazenCodes : « le même builder est repris »).
    if role in CADRAGE:
        return f"{tid}:CADRAGE"
    return f"{tid}:{'FACTORY_BUILDER' if role == 'TARGETED_REPAIR' else role}"


#: Ce que l'agent et les outils sèment sans que ce soit un travail : jamais
#: une écriture reprochable à un rôle.
_BRUIT = ("__pycache__/", ".pytest_cache/", ".hermes/", ".git/", ".mypy_cache/", ".ruff_cache/")


def ecritures_d_un_role_en_lecture(verification: Optional[dict]) -> list[str]:
    """Les fichiers qu'un rôle `permissions: lecture` a pourtant créés, modifiés
    ou supprimés, d'après la mesure du disque (jamais d'après son récit).

    Premier travail Factory réel (2026-10-21) : MISSION_PLANNING, dont la
    consigne dit « ne modifie AUCUN fichier », a écrit `convertir.py` et
    `test_convertir.py`. Le point de restauration, pris *après* lui, a fait de
    ces fichiers l'état de départ : le constructeur n'avait « rien à faire »
    et la vérification concluait « aucun fichier créé ». La permission n'était
    qu'une étiquette du registre."""
    v = verification or {}
    fichiers = [f for k in ("created", "modified", "deleted") for f in (v.get(k) or [])]
    return sorted(f for f in fichiers
                  if not any(b in f.replace("\\", "/") + ("/" if not f.endswith("/") else "")
                             for b in _BRUIT) and not f.endswith(".pyc")
                  # Script de vérification que l'agent sème de lui-même
                  # (`hermes-verify-*.py`) : du bruit d'outil, pas un livrable.
                  and not Path(f).name.startswith("hermes-verify-"))


def conventions_du_projet(workspace: str) -> str:
    for nom in CONVENTIONS:
        f = Path(workspace) / nom
        try:
            if f.is_file() and not f.is_symlink():
                texte = f.read_text(encoding="utf-8", errors="replace")
                if len(texte) <= CONVENTIONS_MAX:
                    return f"({nom})\n{texte}"
                coupe = texte[:CONVENTIONS_MAX].rsplit("\n#", 1)[0]
                return f"({nom}, début — fichier complet dans le workspace)\n{coupe}"
        except OSError:
            continue
    return ""


def projet_neuf(workspace: str) -> bool:
    """Le workspace ne contient aucun fichier de projet : rien que ce que l'agent et les outils sèment (`_BRUIT`).

    Constaté sur le disque, pas déduit de la demande : un dépôt à corriger décrit comme « nouveau » a du code à lire."""
    racine = Path(workspace)
    try:
        for _, sous_dossiers, fichiers in os.walk(racine):
            sous_dossiers[:] = [d for d in sous_dossiers if f"{d}/" not in _BRUIT]
            if fichiers:
                return False
    except OSError:
        return False
    return racine.is_dir()


def ordre_du_plan(plan: list[dict]) -> list[dict]:
    """Les tâches dans un ordre qui respecte `depend_de` (ordre du plan à égalité). Une dépendance inconnue est
    ignorée ; un cycle rend le reste dans l'ordre du plan plutôt que de bloquer."""
    restantes = list(plan or [])
    ids = {x["id"] for x in restantes}
    faites: set[str] = set()
    ordre: list[dict] = []
    while restantes:
        pretes = [x for x in restantes if all(d in faites or d not in ids for d in (x.get("depend_de") or []))]
        if not pretes:
            pretes = restantes[:1]
        x = pretes[0]
        ordre.append(x)
        faites.add(x["id"])
        restantes.remove(x)
    return ordre


#: Un livrable plus petit que cela est un squelette, pas un travail déjà fait.
TAILLE_MIN_LIVRABLE = 80


def deja_fait_sur_le_disque(tache: dict, workspace: str, verification: Optional[dict], *, meme_si_ecrit: bool = False) -> bool:
    """La tâche n'a rien écrit parce que ses livrables sont déjà là : tous présents, non vides, rien de modifié et
    aucun test qui échoue. Carnet (fact_964a5dc0666f, 2026-10-30) : t2 avait écrit `api/auth.py` et `api/user.py`, livrables
    de t3 ; le constructeur de t3 n'avait rien à écrire, la mesure a dit « aucun fichier modifié » et deux échecs ont
    arrêté le travail. Un échec sur parole, jumeau du succès sur parole (`verification.travail_deja_fait` a la même
    logique, mais exige des tests exécutés — impossible avant la tâche des tests)."""
    v = verification or {}
    tests = v.get("tests") or {}
    if tests.get("ran") and tests.get("passed") is False:
        return False
    # `meme_si_ecrit` : le rôle arrêté « sans écriture » a pu écrire ses livrables avant de tourner en rond (Carnet, t6-1,
    # 2026-10-30 : deux fichiers de tests écrits à 21:49 et 21:53, 67 tests verts, puis 35 min de relectures).
    if not meme_si_ecrit and any(v.get(k) for k in ("created", "modified")):
        return False
    livrables = tache.get("livrables") or []
    if not livrables or not workspace:
        return False
    racine = Path(workspace)
    try:
        return all((racine / l).is_file() and (racine / l).stat().st_size >= TAILLE_MIN_LIVRABLE for l in livrables)
    except OSError:
        return False


def controle_de_tache(tache: dict, verification: Optional[dict], qualite: str, *, repare: bool = False,
                      workspace: str = "") -> str:
    """Ce qui ne va pas dans une tâche d'après la mesure de sa mission ; vide si rien. Jamais d'après son récit."""
    v = verification or {}
    tests = v.get("tests") or {}
    if deja_fait_sur_le_disque(tache, workspace, verification):
        return ""
    if qualite == "contredite":
        cause = "la vérification contredit le succès annoncé : " + str(v.get("summary", ""))
        if tests.get("ran") and tests.get("passed") is False and tests.get("output"):
            cause += f"\nTests ({tests.get('runner', '?')}, code {tests.get('exit_code')}) :\n{tests['output'][-1500:]}"
        return cause
    ecrits = [c for k in ("created", "modified") for c in (v.get(k) or [])]
    if tache.get("livrables") and not ecrits:
        return ("la réparation n'a écrit aucun fichier" if repare else "aucun fichier écrit") + \
            " ; livrables attendus : " + ", ".join(tache["livrables"])
    return ""


def _coupe_par_le_delai(res: ResultatRole) -> bool:
    """Le rôle a été arrêté par le délai de son incrément (`execution._lancer_sous_surveillance`), pas par une panne."""
    return res.statut == "erreur" and res.erreur.startswith("délai dépassé")


def _arrete_sans_ecriture(res: ResultatRole) -> bool:
    """Le rôle a été arrêté par la surveillance « aucun fichier modifié » (`execution._lancer_sous_surveillance`)."""
    return res.statut == "bloque" and res.raison_blocage == "sans_progression"


def livrables_absents(workspace: str, echouees: dict[str, dict]) -> list[str]:
    """Pour chaque tâche restée en échec, ses livrables encore absents du disque à la fin de la construction."""
    racine = Path(workspace)
    sortie = []
    for tid, info in (echouees or {}).items():
        manque = [l for l in info.get("livrables") or [] if not (racine / l).exists()]
        if manque:
            sortie.append(f"{tid} : {', '.join(manque)}")
    return sortie


class Orchestrateur:
    def __init__(self, store: StoreFactory, executeur: ExecuteurDeRole, *,
                 registre: Registre | None = None,
                 checkpoint: Callable[[str, str], str] | None = None,
                 demander_accord: Callable[[dict, dict], Awaitable[tuple[str, str]]] | None = None,
                 statut_accord: Callable[[str], str] | None = None,
                 mesurer_cumul: Callable[[str], Optional[dict]] | None = None,
                 diff: Callable[[str, str, dict], str] | None = None,
                 fermer_sessions: Callable[[str, list[str]], Awaitable[None]] | None = None,
                 apres_terminal: Callable[[str], None] | None = None,
                 connaissances: Callable[[dict], str] | None = None,
                 chemin_vu_par_l_agent: Callable[[str], str] | None = None,
                 images: Callable[[str, str], Awaitable[str]] | None = None,
                 rendu: Callable[[str, list[str], str], Awaitable[dict]] | None = None,
                 atelier: Callable[..., dict] | None = None,
                 tester: Callable[[str, str, str], dict] | None = None,
                 tester_acceptation: Callable[[str, list[str], Optional[str]], dict] | None = None,
                 mesurer_rendu: Callable[[str, list[str]], list[str]] | None = None,
                 auditer: Callable[[str, Optional[str]], dict] | None = None,
                 essayer: Callable[[str, Optional[str]], dict] | None = None) -> None:
        self.store = store
        self.executeur = executeur
        self.registre = registre or registre_par_defaut()
        self._checkpoint = checkpoint or (lambda workspace, tid: "")
        self._demander_accord = demander_accord
        self._statut_accord = statut_accord
        self._mesurer_cumul = mesurer_cumul or mesure_changements.cumul
        self._diff = diff or mesure_changements.diff_unifie
        self._fermer_sessions = fermer_sessions
        #: Le chemin du workspace tel que **l'agent** le voit. Sous terminal
        #: isolé c'est `/workspace`, pas le chemin hôte : donné tel quel aux
        #: rôles, il les faisait conclure qu'ils ne pouvaient rien lire
        #: (SECURITY_REVIEW, 2026-10-21 : « unable to read … outside
        #: ALLOWED_PATHS ») — un CHANGES fondé sur le chemin, pas sur le code.
        self._chemin_agent = chemin_vu_par_l_agent or (lambda chemin: chemin)
        #: Appelé quand un travail atteint un état terminal (les jalons d'un
        #: programme avancent dessus). Son échec ne touche jamais le travail.
        self._apres_terminal = apres_terminal
        #: Travaux dont l'opérateur a demandé la pause : prise à la frontière
        #: de l'étape, jamais au milieu d'un rôle (comme l'annulation d'un
        #: objectif autonome — le rôle engagé termine).
        self._pauses: set[str] = set()
        #: Mémoire d'apprentissage (segment facultatif) ; absente = segment vide.
        self._connaissances = connaissances
        #: Les yeux de la Factory (`factory/vision.py`) : descriptions des images du workspace et du
        #: rendu réel d'un site. Absents (tests, machine sans Chromium) : les segments restent vides.
        self._images = images
        self._rendu = rendu
        self._vision: dict[str, dict[str, str]] = {}
        #: L'atelier (`factory/atelier.py`) : `atelier(workspace, projet_id, forcer=False)` prépare, `tester(...)`
        #: rejoue les tests dans le conteneur. Absents (tests, machine sans Docker) : aucune préparation, comme avant.
        self._atelier = atelier
        self._tester = tester
        self._auditer = auditer
        #: Les tests d'acceptation dans l'atelier (`factory/acceptation.py`). Absent : parcours sans tests écrits d'avance.
        self._tester_acceptation = tester_acceptation
        #: Les défauts d'un site que le navigateur mesure (`lancement.mesurer_rendu`), avant toute revue d'interface.
        self._mesurer_rendu = mesurer_rendu
        #: L'essai réel (`factory/essai_reel.py`) : le livrable lancé dans le conteneur, sans réseau. Absent : pas d'essai.
        self._essayer = essayer
        self._fermetures: set[asyncio.Task] = set()
        self._en_cours: set[str] = set()
        self._missions: dict[str, set[str]] = {}

    # ── pilotage ─────────────────────────────────────────────────────

    def actif(self, tid: str) -> bool:
        return tid in self._en_cours

    def au_travail(self) -> bool:
        return bool(self._en_cours)

    async def derouler(self, tid: str) -> dict[str, Any]:
        """Faire avancer le travail jusqu'à un état d'attente ou terminal.
        Un second appel concurrent sur le même travail ne fait rien (pas de
        double exécution)."""
        if tid in self._en_cours:
            return self.store.lire(tid)
        self._en_cours.add(tid)
        try:
            from backend.runs.reconciliation import empreinte_du_processus

            self.store.reprendre_propriete(tid, empreinte_du_processus())
            while True:
                t = self.store.lire(tid)
                etat = Etat(t["statut"])
                if etat in TERMINAUX or etat in (Etat.WAITING_APPROVAL, Etat.BLOCKED, Etat.PAUSED):
                    self._pauses.discard(tid)
                    return t
                if tid in self._pauses:
                    self._pauses.discard(tid)
                    return self._aller(t, Etat.PAUSED, "pause_operateur",
                                       f"suspendu à l'opérateur avant l'étape {etat.value}")
                # H1 (Factory v4) : à 2 × la durée estimée, et au plus tard à 4 h, le travail s'arrête et rend compte. Entre
                # deux étapes seulement : aucun rôle n'est coupé au milieu de son travail.
                h1 = await asyncio.to_thread(delais.fenetre, self.store, t)
                if delais.depasse(h1):
                    rapport = delais.rapport_etape(t, h1)
                    t = self.store.mettre_a_jour(tid, changements={**(t.get("changements") or {}),
                                                                    "h1": {**h1, "depart": None}, "rapport_etape": rapport})
                    publier("rapport_etape", {"travail_id": tid, "rapport": rapport})
                    return self._aller(t, Etat.PAUSED, "rapport_etape", rapport)
                if (t.get("changements") or {}).get("h1") != h1:
                    t = self.store.mettre_a_jour(tid, changements={**(t.get("changements") or {}), "h1": h1})
                etape = getattr(self, f"_etape_{etat.value.lower()}")
                try:
                    await etape(t)
                except _Arret as a:
                    if Etat(self.store.lire(tid)["statut"]) in TERMINAUX:
                        return self.store.lire(tid)  # annulé pendant l'étape
                    t = self._aller(self.store.lire(tid), a.vers, a.raison, a.detail)
                    if a.vers == Etat.BLOCKED:
                        self._tenter_strategie(t, a.raison, a.detail)
                except Exception as exc:  # noqa: BLE001 — jamais un succès par défaut
                    logger.exception("travail %s : erreur interne à l'étape %s", tid, etat.value)
                    if Etat(self.store.lire(tid)["statut"]) not in TERMINAUX:
                        self._aller(t, Etat.BLOCKED, "erreur_interne", f"{type(exc).__name__}: {exc}")
        finally:
            self._en_cours.discard(tid)

    async def annuler(self, tid: str) -> dict[str, Any]:
        t = self.store.lire(tid)
        if Etat(t["statut"]) not in TERMINAUX:
            self._aller(t, Etat.CANCELLED, "operateur", "annulé par l'opérateur")
        for mid in list(self._missions.get(tid, ())):
            try:
                await self.executeur.annuler(mid)
            except Exception:  # noqa: BLE001
                logger.warning("mission %s non interrompue", mid, exc_info=True)
        # Mettre la mission en pause n'arrête pas le tour en cours (Carnet, 2026-10-30 : annulé à 23:27, l'agent écrivait
        # encore à 23:29) : le tour vivant du travail reçoit `session/cancel`.
        from backend.factory.execution import _condamner_les_sessions, _interrompre_les_sessions

        _condamner_les_sessions(tid)  # avant l'interruption : un tour coupé ne doit pas pouvoir être repris
        await _interrompre_les_sessions(tid)
        return self.store.lire(tid)

    def pauser(self, tid: str) -> dict[str, Any]:
        """Suspendre un travail. Rend le travail et si la pause est déjà
        effective : un rôle en cours termine (aucun n'est interrompu au milieu
        de son travail), la pause est prise avant l'étape suivante."""
        t = self.store.lire(tid)
        etat = Etat(t["statut"])
        if etat not in PAUSABLES:
            raise ValueError(f"le travail n'est pas suspendable ({t['statut']})")
        if self.actif(tid):
            self._pauses.add(tid)
            return {**t, "pause_demandee": True}
        return {**self._aller(t, Etat.PAUSED, "pause_operateur", "suspendu à l'opérateur"),
                "pause_demandee": False}

    def reprendre(self, tid: str) -> dict[str, Any]:
        """Lever la pause : retour à l'état où le travail a été suspendu."""
        t = self.store.lire(tid)
        if tid in self._pauses and t["statut"] != Etat.PAUSED.value:
            # Pause demandée mais pas encore prise : on la retire.
            self._pauses.discard(tid)
            return t
        if t["statut"] != Etat.PAUSED.value:
            raise ValueError(f"le travail n'est pas suspendu ({t['statut']})")
        if t["raison_blocage"] in ("plan_a_valider", "questions"):
            # « Reprendre » devant un plan veut dire oui : sans cela il serait remontré sans fin.
            return pilotage.valider_plan(self.store, tid)
        vers = Etat(t["etat_avant_blocage"] or Etat.RECEIVED.value)
        t, _ = self.store.transitionner(tid, vers, raison="reprise", detail="reprise par l'opérateur")
        publier("transition", {"travail_id": tid, "vers": vers.value, "raison": "reprise"})
        return t

    def debloquer_sans_note(self, tid: str, detail: str) -> dict[str, Any]:
        """La même reprise, décidée par Hermes OS : son motif va dans l'historique, pas dans les contraintes lues par l'agent."""
        return self.debloquer(tid, detail=detail)

    def debloquer(self, tid: str, note: str = "", detail: str = "") -> dict[str, Any]:
        """Reprendre un travail bloqué là où il s'était arrêté. Après des
        reprises épuisées, l'opérateur relance un cycle frais (« rework »)."""
        t = self.store.lire(tid)
        if t["statut"] != Etat.BLOCKED.value:
            raise ValueError(f"le travail n'est pas bloqué ({t['statut']})")
        vers = Etat(t["etat_avant_blocage"] or Etat.RECEIVED.value)
        if t["raison_blocage"] == "reprises_epuisees":
            self.store.mettre_a_jour(tid, reprises=0)
            vers = Etat.NEEDS_REPAIR
        if t["raison_blocage"] == "approbation":
            vers = Etat.AUDITING
        if note.strip():
            self.store.mettre_a_jour(tid, contraintes=[*t["contraintes"], f"Note de l'opérateur : {note.strip()}"])
        ch = t.get("changements") or {}
        if (ch.get("h1") or {}).get("depart"):
            # Le temps passé bloqué n'est pas du travail : le 2026-12-23, un déblocage après 3 h s'est mis en pause aussitôt.
            self.store.mettre_a_jour(tid, changements={**ch, "h1": {**ch["h1"], "depart": None}})
        t, _ = self.store.transitionner(tid, vers, raison="debloque", detail=(detail or note)[:500])
        publier("transition", {"travail_id": tid, "vers": vers.value, "raison": "debloque"})
        return t

    async def apres_approbation(self, tid: str) -> dict[str, Any]:
        """Lire la décision Aegis d'un travail en attente — jamais la supposer."""
        t = self.store.lire(tid)
        if t["statut"] != Etat.WAITING_APPROVAL.value or not t["approbation_id"] or self._statut_accord is None:
            return t
        statut = self._statut_accord(t["approbation_id"])
        if statut == "approuvee":
            self._aller(t, Etat.COMPLETED, "approbation", f"approuvé par l'opérateur ({t['approbation_id']})")
        elif statut in ("refusee", "expiree"):
            self._aller(t, Etat.BLOCKED, "approbation", f"approbation {statut}")
        return self.store.lire(tid)

    # ── outils ───────────────────────────────────────────────────────

    def _tenter_strategie(self, t: dict, code: str, detail: str) -> None:
        """H2 : un blocage d'épuisement essaie d'abord une autre stratégie (tracée : transition et événement)."""
        # Les essais se lisent dans les transitions, append-only : une étape qui réécrit `changements` les effaçait, et
        # le travail retentait « session neuve » sans fin (test des reprises bornées, 2026-11-14).
        faits = [{"strategie": x["detail"].split(" ", 1)[0]} for x in self.store.transitions(t["id"])
                 if x["raison"] == "strategie_h2" and x.get("detail")]
        ch = dict(t.get("changements") or {})
        ch["h2"] = {**(ch.get("h2") or {}), "essais": faits}
        servis = tuple(sorted({e["modele"] for e in self.store.executions(t["id"])
                               if e.get("modele") and e["role"] in self.registre.roles
                               and self.registre.role(e["role"]).ecrit}))
        champs = strategies.suivante({**t, "changements": ch}, code, detail, servis=servis)
        if not champs:
            return
        nom = champs.pop("strategie")
        t = self.store.mettre_a_jour(t["id"], **champs)
        publier("strategie", {"travail_id": t["id"], "strategie": nom, "code": code,
                              "essai": len(strategies.essais(t)), "max": strategies.ESSAIS_MAX})
        self._aller(t, Etat.BUILDING, "strategie_h2",
                    f"{nom} (essai {len(strategies.essais(t))}/{strategies.ESSAIS_MAX}) après {code}")

    def _aller(self, t: dict, vers: Etat, raison: str, detail: str = "") -> dict[str, Any]:
        cle = f"{t['cycle']}:{t['statut']}->{vers.value}:{t['version']}"
        nouveau, applique = self.store.transitionner(t["id"], vers, raison=raison, detail=detail, cle=cle)
        if applique:
            publier("transition", {"travail_id": t["id"], "de": t["statut"], "vers": vers.value,
                                   "raison": raison, "detail": detail[:500], "cycle": nouveau["cycle"],
                                   "titre": t.get("titre", "")[:120]})
            if vers in TERMINAUX:
                self._liberer_sessions(t["id"])
                self._notifier_terminal(t["id"])
        return nouveau

    def _notifier_terminal(self, tid: str) -> None:
        if self._apres_terminal is None:
            return
        try:
            self._apres_terminal(tid)
        except Exception:  # noqa: BLE001 — un programme en panne ne défait pas un travail clos
            logger.exception("suite du travail %s (programme) en échec", tid)

    def _liberer_sessions(self, tid: str) -> None:
        """Un travail clos ne reprendra plus : ses sessions ACP (une par rôle)
        sont fermées au lieu d'attendre la purge d'inactivité."""
        if self._fermer_sessions is None:
            return
        portees = sorted({_portee(tid, r) for r in self.registre.roles})
        try:
            tache = asyncio.get_running_loop().create_task(self._fermer_sessions(tid, portees))
        except RuntimeError:
            return
        # Référence forte : une tâche sans référence peut être ramassée en vol.
        self._fermetures.add(tache)
        tache.add_done_callback(self._fermetures.discard)

    @staticmethod
    def _visuel(t: dict) -> bool:
        return consignes.est_visuel(t.get("titre", ""), t.get("demande", ""))

    async def _preparer_images(self, t: dict) -> None:
        """Décrit une fois les images du workspace (cache sur disque) pour les rôles qui écrivent ou jugent."""
        if self._images is None or "images" in self._vision.get(t["id"], {}):
            return
        try:
            texte = await self._images(t["workspace"], t["demande"])
        except Exception as exc:  # noqa: BLE001 — la Factory continue, et le dit
            logger.warning("images du travail %s non décrites : %s", t["id"], exc)
            texte = f"Les images n'ont pas pu être décrites ({type(exc).__name__}: {exc})."[:300]
        self._vision.setdefault(t["id"], {})["images"] = texte

    async def _preparer_rendu(self, t: dict, chemins: list[str]) -> None:
        """Photographie et décrit le site touché, avant les revues : le rôle de vision juge ce qu'il a vu."""
        if self._rendu is None or not self._visuel(t):
            return
        try:
            res = await self._rendu(t["workspace"], chemins, t["demande"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("rendu du travail %s non décrit : %s", t["id"], exc, exc_info=True)
            res = {"texte": f"Le rendu n'a pas pu être décrit ({type(exc).__name__}: {exc}).", "captures": []}
        if not res.get("texte"):
            return
        ch = dict(t.get("changements") or {})
        from backend.factory.vision import comparer_mesures

        evolution = comparer_mesures((ch.get("rendu") or {}).get("mesures") or [], res.get("mesures") or [])
        if evolution:
            res["texte"] = f"{res['texte']}\n\n{evolution}"
        self._vision.setdefault(t["id"], {})["rendu"] = res["texte"]
        ch["rendu"] = {"texte": res["texte"], "captures": res.get("captures", []), "mesures": res.get("mesures", [])}
        self.store.mettre_a_jour(t["id"], changements=ch)

    def _donnees(self, t: dict, **extra: Any) -> dict[str, Any]:
        vision = self._vision.get(t["id"], {})
        d = {"images": vision.get("images", ""),
             "rendu": vision.get("rendu") or ((t.get("changements") or {}).get("rendu") or {}).get("texte", ""),
             "objectif": t["titre"], "demande": t["demande"],
             "workspace": {"chemin": self._chemin_agent(t["workspace"]), "projet": t["projet_id"]},
             "contraintes": t["contraintes"], "specification": t["specification"],
             "criteres": t["criteres"], "plan": t["plan"], "validations": t["validations"],
             "conventions_projet": pilotage.avec_la_fiche(t["projet_id"], conventions_du_projet(t["workspace"])),
             "carte_projet": carte.carte(t["workspace"], ((t.get("changements") or {}).get("construction") or {}).get("faites")),
             "connaissances": self._connaissances(t) if self._connaissances else "",
             "acceptation": acceptation.segment(self._tests(t))}
        changements = t.get("changements") or {}
        if changements.get("verification"):
            v = changements["verification"]
            d["changements"] = {"créés": ", ".join(v.get("created", [])),
                                "modifiés": ", ".join(v.get("modified", [])),
                                "supprimés": ", ".join(v.get("deleted", [])),
                                "tests": (v.get("tests") or {}).get("summary") if isinstance(v.get("tests"), dict) else None,
                                "qualité": changements.get("qualite")}
            statique = analyse_statique.texte(changements.get("analyse_statique"))
            if statique:
                d["changements"]["analyse statique"] = statique
        if changements.get("diff"):
            d["diff"] = f"```diff\n{changements['diff']}\n```"
        d.update(extra)
        return d

    @staticmethod
    def _tests(t: dict) -> dict[str, str]:
        return ((t.get("changements") or {}).get("acceptation") or {}).get("fichiers") or {}

    @staticmethod
    def _gabarit(t: dict) -> gabarit.Gabarit:
        if pilotage.rapide(t):
            return gabarit.RAPIDE
        if pilotage.court(t):
            return gabarit.COURT
        return gabarit.classer(t["titre"], t["demande"], recettes.classer(t["titre"], t["demande"]))

    async def _role(self, t: dict, rid: str, donnees: dict[str, Any], *,
                    taches: list[dict] | None = None,
                    lecteur: Callable[[str], Any] | None = None,
                    par_tache: bool = False, noms_acceptation: list[str] | None = None,
                    portee: str | None = None, impose: str | None = None) -> tuple[dict, ResultatRole]:
        """Une intervention : contexte préparé (ou refus), mission, lecture.
        `lecteur` valide la sortie : illisible → intervention en erreur."""
        role = self.registre.role(rid)
        neuf = rid in CADRAGE and await asyncio.to_thread(projet_neuf, t["workspace"])
        consigne = consignes.consigne(rid, visuel=self._visuel(t), neuf=neuf)
        if role.ecrit:
            consigne = self._format_d_edition(role) + consigne
        recette = recettes.classer(t["titre"], t["demande"]).id
        donnees = {**donnees, "skills": consignes.skills_imposes(rid, recette, t["titre"], t["demande"])}
        try:  # I2 : les leçons du rôle pour ce type de mission (ou ce dépôt existant)
            appris = lecons.actives(rid, lecons.portee(recette, t.get("projet_id") or "", _sur_depot_existant(t["workspace"])))
        except Exception:  # noqa: BLE001 — une leçon illisible n'arrête jamais un rôle
            logger.warning("leçons du rôle %s illisibles", rid, exc_info=True)
            appris = []
        if appris:
            donnees["lecons"] = "\n".join(f"- {x}" for x in appris)
        try:
            modele, prep = await self._preparer(role, donnees, consigne, neuf=neuf)
        except (contexte.ContexteObligatoireManquant, contexte.ContextBudgetError) as exc:
            e = self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role=rid, statut="bloque",
                                            raison=str(exc))
            self.store.fermer_execution(e["id"], statut="bloque", erreur=str(exc))
            raise _Arret(Etat.BLOCKED, "contexte_obligatoire", str(exc)) from exc
        e = self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role=rid, contexte=prep.en_dict())
        publier("role_demarre", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"],
                                 "execution_id": e["id"]})
        demande = DemandeRole(travail_id=t["id"], cycle=t["cycle"], role=role, prompt=prep.texte,
                              workspace=t["workspace"], projet_id=t["projet_id"],
                              titre=f"[{rid}] {t['titre']}"[:200],
                              portee_session=strategies.portee(portee or _portee(t["id"], rid), t), taches=taches or [],
                              modele=impose or strategies.modele_impose(t, role.ecrit) or modele,
                              par_tache=par_tache, acceptation=list(noms_acceptation or []))
        from backend.factory import modeles

        # Relevé avant de lancer : après coup, l'attribution a pu changer, et un repli ne se distinguerait plus du choix.
        attendu = demande.modele or modeles.modele_du_role(role) or ""
        # Le relais borne chaque appel d'après le rôle qui parle : le cadrage en fait passer trois par la même session.
        conduite.annoncer(demande.portee_session, rid)
        try:
            res = await self.executeur.executer(demande)
        except Exception as exc:  # noqa: BLE001
            res = ResultatRole(statut="erreur", erreur=f"{type(exc).__name__}: {exc}")
        refus_modele = res.erreur if res.statut == "bloque" and res.raison_blocage == "ressource" else ""
        res = await self._replier_si_refuse(t, rid, demande, res)
        if res.statut == "erreur" and "session de rôle perdue" in (res.erreur or "") and self._fermer_sessions is not None:
            # L'erreur la plus fréquente des 80 premiers travaux (20 fois) : la session de l'agent est morte, le travail non. Une
            # session neuve reprend l'étape, avec la même politique ; une seule fois.
            publier("panne", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"], "raison": res.erreur[:200], "relance": True})
            if res.mission_id:
                self._missions.setdefault(t["id"], set()).add(res.mission_id)
            try:
                await self._fermer_sessions(t["id"], [demande.portee_session])
                if self.store.lire(t["id"])["statut"] != Etat.CANCELLED.value:
                    res = await self.executeur.executer(demande)
            except Exception as exc:  # noqa: BLE001
                res = ResultatRole(statut="erreur", erreur=f"{type(exc).__name__}: {exc}")
        if res.statut == "erreur" and "pas obtenu de place" in (res.erreur or ""):
            # Banc du 2026-11-07 : un rôle arrêté à son délai gardait la seule place d'exécution, et les deux rôles
            # suivants attendaient 20 min chacun avant d'échouer. Une relance, une seule, et dite.
            logger.warning("rôle %s du travail %s : %s ; relance", rid, t["id"], res.erreur[:200])
            publier("panne", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"], "raison": res.erreur[:200],
                              "relance": True})
            if res.mission_id:
                self._missions.setdefault(t["id"], set()).add(res.mission_id)
            try:
                res = await self.executeur.executer(demande)
            except Exception as exc:  # noqa: BLE001
                res = ResultatRole(statut="erreur", erreur=f"{type(exc).__name__}: {exc}")
        if res.mission_id:
            self._missions.setdefault(t["id"], set()).add(res.mission_id)
        if res.modele_demande and res.modele and res.modele_demande not in res.modele.split(", "):
            note = f"modèle servi « {res.modele} » ≠ modèle demandé « {res.modele_demande} »"
            logger.warning("rôle %s du travail %s : %s", rid, t["id"], note)
            publier("ecart_modele", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"],
                                     "demande": res.modele_demande, "servi": res.modele})
            res.erreur = f"{res.erreur} ; {note}" if res.erreur else note
        if res.statut == "termine" and not role.ecrit:
            ecrits = ecritures_d_un_role_en_lecture(res.verification)
            if ecrits:
                res = ResultatRole(
                    statut="bloque", sortie=res.sortie, mission_id=res.mission_id,
                    modele=res.modele, verification=res.verification,
                    raison_blocage="ecriture_interdite",
                    erreur=f"rôle en lecture seule, mais le workspace a changé : {', '.join(ecrits[:8])}")
        activite = await asyncio.to_thread(activite_mesuree.de_la_mission, res.mission_id) if res.mission_id else {}
        verdict, findings = "", []
        if role.revue and res.statut == "termine":
            v = revues.lire_verdict(res.sortie)
            if (v.verdict == "INVALIDE" and v.raison.startswith("aucune ligne")
                    and len((res.sortie or "").strip()) >= self.REVUE_SUBSTANTIELLE):
                res, v = await self._redemander_le_verdict(t, rid, demande, res, v)
            verdict, findings = v.verdict, v.findings
            if v.verdict == "INVALIDE":
                res.erreur = res.erreur or v.raison
        if lecteur is not None and res.statut == "termine":
            try:
                lecteur(res.sortie)
            except consignes.SortieIllisible as exc:
                res.erreur = f"sortie illisible : {exc}"
                verdict = "INVALIDE"
        statut = res.statut if res.statut != "termine" or verdict != "INVALIDE" else "erreur"
        if not role.revue and verdict == "INVALIDE":
            verdict = ""
        e = self.store.fermer_execution(e["id"], statut=statut, verdict=verdict, findings=findings,
                                        sortie=res.sortie, mission_id=res.mission_id,
                                        modele=res.modele or _modeles_vus_par_le_relais(t["id"], rid, e["debut"]),
                                        erreur=res.erreur,
                                        contexte={**prep.en_dict(), "activite": activite,
                                                  "modele_attendu": attendu, "refus_modele": (refus_modele or "")[:200],
                                                  "modele_engage": modele or res.modele_demande
                                                  or modeles.modele_du_role(role) or ""})
        publier("role_termine", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"],
                                 "statut": statut, "verdict": verdict, "mission_id": res.mission_id})
        await self._liberer_la_session(t["id"], rid)
        if res.raison_blocage == "ecriture_interdite":
            # Jamais « facultatif » : TEST_DESIGNER tolère un échec (le travail
            # continue sans validations), pas une écriture hors contrat. Constaté
            # au huitième lancement réel : l'écriture, détectée et tracée `bloque`,
            # n'arrêtait rien — le constructeur partait d'un workspace déjà
            # rempli et la vérification ne mesurait « aucun changement ».
            raise _Arret(Etat.BLOCKED, "ecriture_interdite", f"{rid} : {res.erreur}")
        return e, res

    @staticmethod
    def _format_d_edition(role: Role) -> str:
        """La consigne du format d'édition du modèle de ce rôle (`edition.py`) ; vide si aucun n'est imposé."""
        try:
            from backend.factory import edition, modeles

            return edition.consigne(modeles.modele_du_role(role) or "")
        except Exception:  # noqa: BLE001 — jamais un travail bloqué pour une consigne de confort
            return ""

    async def _preparer(self, role: Role, donnees: dict[str, Any], consigne: str, *,
                        neuf: bool = False) -> tuple[str, Any]:
        """Le contexte d'un rôle, calculé contre la fenêtre **chargée** et le socle mesuré de l'agent.

        Rend `(modele, contexte)`. `modele` est vide tant que celui du rôle suffit ; sinon c'est sa
        variante de fenêtre double, quand socle + prompt dépasseraient `SEUIL_BASCULE` de la fenêtre. Toute
        mesure qui échoue ramène au budget historique : jamais un travail bloqué pour une mesure."""
        from backend.factory import modeles, socle

        modele = ""
        try:
            tag = modeles.modele_du_role(role)
            fenetre = modeles.fenetre_du_modele(tag)
            base = await asyncio.to_thread(socle.socle_du_role, role.toolsets_pour(projet_neuf=neuf))
        except Exception:  # noqa: BLE001
            logger.warning("socle du rôle %s non mesuré : budget historique", role.id, exc_info=True)
            return "", contexte.preparer(role, donnees, consigne=consigne)
        prep = contexte.preparer(role, donnees, consigne=consigne, fenetre=fenetre, socle=base)
        longue = modeles.VARIANTE_LONGUE.get(tag or "")
        if longue and fenetre and (base["jetons"] + prep.utilise_estime) > SEUIL_BASCULE * fenetre:
            fenetre_longue = modeles.fenetre_du_modele(longue)
            if fenetre_longue and fenetre_longue > fenetre:
                logger.warning("rôle %s : %d jetons de socle + prompt dans %d (%s) — %s engagé", role.id,
                               base["jetons"] + prep.utilise_estime, fenetre, tag, longue)
                publier("bascule_fenetre", {"role": role.id, "de": tag, "vers": longue,
                                            "socle_et_prompt": base["jetons"] + prep.utilise_estime,
                                            "fenetre": fenetre})
                modele = longue
                prep = contexte.preparer(role, donnees, consigne=consigne, fenetre=fenetre_longue, socle=base)
        return modele, prep

    #: Les seuls rôles dont la session survit à leur intervention : le
    #: constructeur et la réparation partagent la même (le « même builder est
    #: repris »). Tous les autres ne se rejouent pas dans leur session.
    _ROLES_A_SESSION_PARTAGEE = ("FACTORY_BUILDER", "TARGETED_REPAIR", *CADRAGE)

    async def _liberer_la_session(self, tid: str, rid: str) -> None:
        """Ferme la session ACP d'un rôle dès qu'il a fini.

        Le harnais plafonne les sessions d'agent vivantes (6). La Factory en
        gardait une par rôle jusqu'à la fin du travail : au quatrième rôle de
        deux travaux, le plafond était atteint et EVIDENCE_AUDIT retombait sur
        le mode jetable (« harnais écarté : 6 sessions déjà »), où le
        workspace n'est pas monté sur `/workspace` — l'auditeur a conclu à un
        workspace vide et rendu CHANGES sur des fichiers présents sur le
        disque (travail réel du 2026-10-21)."""
        if self._fermer_sessions is None or rid in self._ROLES_A_SESSION_PARTAGEE:
            return
        try:
            await self._fermer_sessions(tid, [_portee(tid, rid)])
        except Exception:  # noqa: BLE001 — la purge d'inactivité reste le filet
            logger.warning("session du rôle %s (travail %s) non fermée", rid, tid, exc_info=True)

    #: Une revue sans verdict n'est relancée pour son seul verdict que si elle a été faite : les deux cas mesurés
    #: (2 053 et 2 222 caractères) finissaient sur leurs constats. Une réponse muette (« je vérifie… ») garde le second
    #: essai en session neuve.
    REVUE_SUBSTANTIELLE = 500
    #: La relance d'une revue rendue sans conclusion : la revue est faite, il ne manque que sa ligne de verdict.
    RELANCE_VERDICT = ("Hermes OS n'a trouvé aucune ligne `VERDICT:` dans ta revue. Ne relis rien et n'ouvre aucun outil : "
                       "rends seulement ta conclusion, avec `VERDICT: PASS` ou `VERDICT: CHANGES` sur la première ligne, "
                       "puis tes constats dans le format demandé.")

    async def _redemander_le_verdict(self, t: dict, rid: str, demande: DemandeRole, res: ResultatRole,
                                     v: Any) -> tuple[ResultatRole, Any]:
        """Une relance courte, dans la session de la revue, qui ne demande que le verdict (décision de la Factory v4).

        Banc du 2026-11-07 au 12 : deux revues de code passées en erreur pour une conclusion absente (« ## Analyse… »,
        « All 27 acceptance tests pass… »), et le travail repartait sur une revue complète ou s'arrêtait."""
        publier("verdict_douteux", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"], "raison": v.raison[:200],
                                    "relance": True})
        try:
            # Au modèle qui a fait la revue : le 2026-12-24, Inkling refusé faute de place, Bonsai l'avait remplacé, et la
            # relance redemandait Inkling. Refusée, elle a fait jeter une revue complète de 8 min.
            relance = await self.executeur.executer(replace(demande, prompt=self.RELANCE_VERDICT,
                                                            modele=res.modele_demande or res.modele.split(", ")[-1] or demande.modele))
        except Exception as exc:  # noqa: BLE001 — la revue garde son erreur d'origine
            logger.warning("relance du verdict de %s : %s", rid, exc)
            return res, v
        if relance.statut != "termine":
            return res, v
        v2 = revues.lire_verdict(relance.sortie)
        if v2.verdict == "INVALIDE":
            return res, v
        if relance.mission_id:
            self._missions.setdefault(t["id"], set()).add(relance.mission_id)
        res.sortie = f"{res.sortie}\n\n{relance.sortie}"
        return res, v2

    async def _replier_si_refuse(self, t: dict, rid: str, demande: DemandeRole, res: ResultatRole) -> ResultatRole:
        """Un refus du runtime ne dit rien du travail : il se rejoue sur un autre modèle, jamais il n'arrête tout."""
        essayes: tuple[str, ...] = ()
        while res.statut == "bloque" and res.raison_blocage == "ressource":
            from backend.factory import modeles

            # m9 du 2026-11-07 : annulé à 07:13, le travail lançait encore un repli à 07:18 et évinçait le modèle du suivant.
            if self.store.lire(t["id"])["statut"] == Etat.CANCELLED.value:
                return res
            actuel = demande.modele or res.modele_demande or self._modele_de_revue(rid)
            suivant = modeles.repli_ressource(actuel, essayes)
            if not suivant:
                return res
            essayes += (actuel,)
            logger.warning("rôle %s du travail %s : %s refusé (%s), repli sur %s",
                           rid, t["id"], actuel, res.erreur[:160], suivant)
            publier("repli_modele", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"], "refuse": actuel,
                                     "repli": suivant, "raison": res.erreur[:200]})
            if res.mission_id:
                self._missions.setdefault(t["id"], set()).add(res.mission_id)
            demande = replace(demande, modele=suivant)
            try:
                res = await self.executeur.executer(demande)
            except Exception as exc:  # noqa: BLE001
                return ResultatRole(statut="erreur", erreur=f"{type(exc).__name__}: {exc}")
        return res

    @staticmethod
    def _bloquer_si_pas_termine(rid: str, res: ResultatRole) -> None:
        if res.statut == "termine" and res.erreur.startswith("sortie illisible"):
            raise _Arret(Etat.BLOCKED, "sortie_illisible", f"{rid} : {res.erreur}")
        if res.statut == "bloque":
            raise _Arret(Etat.BLOCKED, res.raison_blocage or "ressource",
                         f"{rid} : {res.erreur or 'attente'}"
                         + (f" (approbation {res.approbation_id})" if res.approbation_id else ""))
        if res.statut != "termine":
            raise _Arret(Etat.BLOCKED, "service_indisponible", f"{rid} : {res.erreur or 'échec d’exécution'}")

    # ── étapes ───────────────────────────────────────────────────────

    async def _etape_received(self, t: dict) -> None:
        """Triage déterministe : un workspace réel et une demande."""
        ws = Path(t["workspace"] or "")
        if not t["workspace"] or not ws.is_dir():
            raise _Arret(Etat.BLOCKED, "information", f"workspace introuvable : {t['workspace'] or '(vide)'}")
        if not t["demande"].strip():
            raise _Arret(Etat.BLOCKED, "information", "demande vide")
        recette = recettes.classer(t["titre"], t["demande"])
        publier("recette", {"travail_id": t["id"], **recette.en_dict()})
        self._aller(t, Etat.TRIAGED, "triage",
                    f"workspace {t['workspace']} ; {len(t['criteres'])} critère(s) fourni(s) ; "
                    f"recette « {recette.libelle} »")

    async def _etape_triaged(self, t: dict) -> None:
        gab = self._gabarit(t)
        publier("gabarit", {"travail_id": t["id"], **gab.en_dict()})
        if gab.direct:
            spec, criteres = gabarit.specification_directe(t["titre"], t["demande"])
            raison = f"gabarit « {gab.libelle} » : la demande tient lieu de spécification"
            self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="SPEC_WRITER", statut="non_applicable", raison=raison)
            t = self.store.mettre_a_jour(t["id"], specification=spec, criteres=list(dict.fromkeys([*t["criteres"], *criteres])))
            self._aller(t, Etat.SPECIFIED, "specification", raison)
            return
        await self._preparer_images(t)
        # Une seconde chance, une seule : un spécifieur qui répond par une question (rejeu
        # fact_899221a86c3d, 2026-10-22 : « Quelle est la cible principale… ? », 224 caractères)
        # n'a pas échoué sur le fond, il n'a pas rendu le document. Rien n'est inventé : le même
        # contexte est rejoué, et si la deuxième sortie est encore illisible le travail s'arrête.
        for essai in (1, 2):
            _, res = await self._role(t, "SPEC_WRITER", self._donnees(t),
                                      lecteur=consignes.lire_specification, impose=self._cadreur(t))
            statut, raison = consignes.lire_rapport_construction(res.sortie)
            if statut == "BLOCKED" and not (consignes.vide_pris_pour_un_blocage(res.sortie, raison)
                                            and await asyncio.to_thread(projet_neuf, t["workspace"])):
                # m10 du 2026-11-06 : la spécification disait que le ticket et la production étaient hors d'atteinte, et rien ne
                # l'écoutait : constructeur, diagnostic et réparation sur un workspace vide.
                raise _Arret(Etat.BLOCKED, "information", f"SPEC_WRITER : {raison}")
            if essai == 2 or not (res.statut == "termine" and res.erreur.startswith("sortie illisible")):
                break
            logger.warning("SPEC_WRITER du travail %s : sortie illisible (%s), nouvel essai", t["id"], res.erreur)
        self._bloquer_si_pas_termine("SPEC_WRITER", res)
        try:
            spec, criteres = consignes.lire_specification(res.sortie)
        except consignes.SortieIllisible as exc:
            raise _Arret(Etat.BLOCKED, "sortie_illisible", f"SPEC_WRITER : {exc}") from exc
        fusion = list(dict.fromkeys([*t["criteres"], *criteres]))
        t = self.store.mettre_a_jour(t["id"], specification=spec, criteres=fusion)
        self._aller(t, Etat.SPECIFIED, "specification", f"{len(fusion)} critère(s) d'acceptation")

    def _cadreur(self, t: dict) -> str | None:
        """En parcours court, celui qui écrit les tests écrit aussi le besoin : même modèle, même session (`CADRAGE`), une bascule de
        moins. Ailleurs, chaque rôle garde le modèle de l'Arsenal."""
        if not pilotage.court(t):
            return None
        from backend.factory import modeles

        try:
            return modeles.modele_du_role(self.registre.role("TEST_DESIGNER"))
        except Exception:  # noqa: BLE001 — sans catalogue lisible, le modèle ordinaire du rôle sert
            return None

    def _montrer_le_plan(self, t: dict) -> None:
        """S'arrête avant les tests et le code quand l'opérateur veut voir le plan, ou qu'une décision lui revient. Une pause, pas
        un blocage : la place d'exécution se libère, le travail suivant de la file passe."""
        raison = pilotage.arret_avant_le_code(t)
        if raison:
            raise _Arret(Etat.PAUSED, *raison)

    async def _etape_specified(self, t: dict) -> None:
        if pilotage.plan_valide(t) and t["plan"]:
            t = await self._ecrire_les_tests(t, "plan validé par l'opérateur")
            self._aller(t, Etat.PLANNED, "plan_valide", f"{len(t['plan'])} tâche(s), validées par l'opérateur")
            return
        seuil = self.registre.parcours_court_max_criteres
        gab = self._gabarit(t)
        if gab.direct:
            raison = f"gabarit « {gab.libelle} » : une seule tâche, le disque juge"
            plan = [{"id": "t1", "titre": t["titre"][:200], "objectif": t["demande"][:4000],
                     "depend_de": [], "livrables": [], "validation": ""}]
            for rid in ("MISSION_PLANNING", "TEST_DESIGNER"):
                self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role=rid, statut="non_applicable", raison=raison)
            t = self.store.mettre_a_jour(t["id"], plan=plan)
            self._aller(t, Etat.PLANNED, "gabarit", raison)
            return
        if consignes.est_page_unique(t["titre"], t["demande"]):
            # Une page se construit d'un seul tenant : hero, sections et feuille de style se
            # répondent. Découpée (« charte », puis « sections 1-5 »), elle recevait des fondations
            # avant tout contenu — constaté sur l'essai 11 (2026-10-22). Le constructeur reçoit la
            # demande d'origine, mot pour mot, comme objectif.
            raison = "page à construire d'un seul tenant : pas de découpage en couches"
            plan = [{"id": "t1", "titre": t["titre"][:200], "objectif": t["demande"][:4000],
                     "depend_de": [], "livrables": [], "validation": ""}]
            for rid in ("MISSION_PLANNING", "TEST_DESIGNER"):
                self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role=rid,
                                            statut="non_applicable", raison=raison)
            t = self.store.mettre_a_jour(t["id"], plan=plan)
            self._montrer_le_plan(t)
            self._aller(t, Etat.PLANNED, "page_unique", raison)
            return
        # Sans plan seulement si des tests peuvent dire que c'est fini : sinon le découpage reste le seul garde-fou.
        sans_plan = gab.sans_plan and self._tester_acceptation is not None
        if sans_plan or (seuil and len(t["criteres"]) <= seuil):
            # Parcours court : une spécification de quelques critères tient
            # en une tâche. La planifier coûterait une mission (et un modèle
            # chargé) pour un plan d'une ligne. Tracé, jamais implicite.
            raison = (f"gabarit « {gab.libelle} » : une seule tâche de construction" if sans_plan else
                      f"parcours court : {len(t['criteres'])} critère(s) ≤ {seuil} — une seule tâche de construction")
            plan = [{"id": "t1", "titre": t["titre"][:200],
                     "objectif": "Réaliser la spécification et satisfaire chaque critère d'acceptation",
                     "depend_de": [], "livrables": [], "validation": ""}]
            self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="MISSION_PLANNING",
                                        statut="non_applicable", raison=raison)
            t = self.store.mettre_a_jour(t["id"], plan=plan)
            self._montrer_le_plan(t)
            t = await self._ecrire_les_tests(t, raison)
            self._aller(t, Etat.PLANNED, "parcours_court", raison)
            return
        _, res = await self._role(t, "MISSION_PLANNING", self._donnees(t), lecteur=consignes.lire_plan)
        self._bloquer_si_pas_termine("MISSION_PLANNING", res)
        try:
            plan = consignes.lire_plan(res.sortie)
        except consignes.SortieIllisible as exc:
            raise _Arret(Etat.BLOCKED, "sortie_illisible", f"MISSION_PLANNING : {exc}") from exc
        plan = await self._plan_acceptable(t, plan)
        # Un incrément construit au plus `TAILLE_INCREMENT` fichiers. Carnet t6 (2026-10-30) : six fichiers de tests et un
        # README demandés d'un coup, un seul appel de génération de 20 min (`api_calls=1`, ~25 jetons/s) et aucun fichier
        # écrit. Le plan reste celui du planificateur ; Hermes OS ne fait que le trancher.
        plan = consignes.decouper_plan(plan, taille=consignes.TAILLE_INCREMENT)
        t = self.store.mettre_a_jour(t["id"], plan=plan)
        socle = consignes.lire_socle(res.sortie)
        if socle:
            ch = dict(t.get("changements") or {})
            ch["socle"] = {"id": socle, "pose": []}
            t = self.store.mettre_a_jour(t["id"], changements=ch)
        self._montrer_le_plan(t)
        t = await self._ecrire_les_tests(t, f"{len(t['criteres'])} critère(s), {len(plan)} tâche(s)")
        self._aller(t, Etat.PLANNED, "plan", f"{len(plan)} tâche(s)")

    async def _ecrire_les_tests(self, t: dict, contexte_du_plan: str) -> dict:
        """TEST_DESIGNER écrit les tests d'acceptation, Hermes OS les pose. Facultatif pour la suite, mais visible : sans
        tests lisibles après un second essai, le travail garde le parcours par revues, et l'audit par un modèle."""
        recette = recettes.classer(t["titre"], t["demande"])
        if self._tester_acceptation is None or recette.id not in recettes.A_TESTS:
            self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="TEST_DESIGNER", statut="non_applicable",
                                        raison=f"recette « {recette.libelle} » : le rendu ou la construction décide ({contexte_du_plan})")
            return t

        def lecteur(sortie: str) -> Any:
            try:
                return acceptation.lire(sortie)
            except acceptation.TestsIllisibles as exc:
                raise consignes.SortieIllisible(str(exc)) from exc

        def poser_et_noter(lu: dict) -> dict:
            ch = dict(self.store.lire(t["id"]).get("changements") or {})
            ch["acceptation"] = {"fichiers": lu["fichiers"], "dependances": lu["dependances"],
                                 **({"tolere": lu["tolere"]} if lu.get("tolere") else {})}
            publier("acceptation", {"travail_id": t["id"], "fichiers": len(lu["fichiers"]),
                                    **({"tolere": lu["tolere"]} if lu.get("tolere") else {})})
            return self.store.mettre_a_jour(t["id"], changements=ch, validations=[
                {"critere": "tests d'acceptation", "commande": f"{acceptation.DOSSIER}/{n}", "attendu": "verts"}
                for n in sorted(lu["fichiers"]) if n != acceptation.CONFTEST])

        e, res = await self._role(t, "TEST_DESIGNER", self._donnees(t), lecteur=lecteur)
        if e["statut"] == "termine":
            lu = acceptation.lire(res.sortie)
            if not lu["fichiers"]:
                publier("acceptation", {"travail_id": t["id"], "fichiers": 0, "raison": lu["aucun"][:200]})
                return t
            await asyncio.to_thread(acceptation.poser, t["workspace"], lu)
            return poser_et_noter(lu)
        logger.warning("TEST_DESIGNER du travail %s, essai 1 : %s", t["id"], res.erreur)
        partiel = acceptation.lire_par_fichier(res.sortie or "")
        if partiel["refus"]:
            # Le concepteur a rendu des fichiers, certains refusés : il les corrige dans sa session, où sa réponse est encore
            # sous ses yeux, et ne rend que ceux-là. m4 du 2026-11-07 : un seul nom de fichier refusé faisait tout réécrire
            # dans une session neuve, 8 à 35 min, et la seconde réponse était rejetée pour la même raison une fois sur deux.
            refus = "\n".join(f"- {nom} : {raison}" for nom, raison in partiel["refus"].items())
            gardes = ", ".join(sorted(partiel["fichiers"])) or "aucun"
            echec = ("Hermes OS a lu ta réponse précédente. Ces fichiers sont refusés :\n" + refus + "\n"
                     f"Fichiers acceptés, à ne pas rendre de nouveau : {gardes}.\n"
                     "Rends seulement chaque fichier refusé, corrigé, en entier, dans le même format (`FICHIER: nom` puis son "
                     "bloc de code). Noms permis : `test_<tâche>_<sujet>.py`, `<tâche>_<sujet>.test.mjs`, et un seul "
                     "`conftest.py` pour des fixtures partagées ; aucun dossier, aucun autre fichier d'aide.")
            e, res = await self._role(t, "TEST_DESIGNER", self._donnees(t, echec=echec), lecteur=None)
            second = acceptation.lire_par_fichier(res.sortie or "") if e["statut"] == "termine" else {"fichiers": {}, "refus": {}, "dependances": []}
            fichiers = {**partiel["fichiers"], **second["fichiers"]}
            restants = sorted(set(partiel["refus"]) - set(second["fichiers"]) | set(second["refus"]))
            utilisable = any(n != acceptation.CONFTEST for n in fichiers) and acceptation.CONFTEST not in restants
            publier("acceptation_corrigee", {"travail_id": t["id"], "refuses": sorted(partiel["refus"]),
                                              "restants": restants, "gardes": utilisable})
            if utilisable:
                # Des fixtures encore refusées feraient échouer tous les tests, sans que le constructeur y puisse rien :
                # dans ce cas seulement, rien n'est posé. Un fichier de tests manquant laisse sa tâche sans preuve, pas le reste.
                lu = {"fichiers": fichiers, "dependances": sorted({*partiel["dependances"], *second["dependances"]})}
                await asyncio.to_thread(acceptation.poser, t["workspace"], lu)
                return poser_et_noter(lu)
            logger.warning("TEST_DESIGNER du travail %s : fichiers encore refusés après correction : %s", t["id"], restants)
            return t
        # Rien d'exploitable dans la réponse (boucle, texte sans bloc) : une session neuve. m3 du 2026-11-07 : le premier essai
        # avait rempli le cadrage à 58 000 jetons de raisonnement, le second y fermait la fenêtre.
        # L'erreur exacte, sinon la session neuve refait la même réponse (décision Q18 du 2026-11-12).
        echec = (f"Ta réponse précédente n'a pas pu être lue par Hermes OS : {res.erreur or 'aucune réponse'}.\n"
                 "Rends chaque fichier de tests ainsi : une ligne `FICHIER: test_<tâche>_<sujet>.py` (ou "
                 "`<tâche>_<sujet>.test.mjs`), puis son code complet dans un bloc ``` fermé. Garde la réponse courte : "
                 "peu de tests, mais complets.")
        e, res = await self._role(t, "TEST_DESIGNER", self._donnees(t, echec=echec), lecteur=lecteur,
                                  portee=f"{t['id']}:TEST_DESIGNER:essai-2")
        if e["statut"] == "termine":
            lu = acceptation.lire(res.sortie)
            if not lu["fichiers"]:
                publier("acceptation", {"travail_id": t["id"], "fichiers": 0, "raison": lu["aucun"][:200]})
                return t
            await asyncio.to_thread(acceptation.poser, t["workspace"], lu)
            return poser_et_noter(lu)
        logger.warning("TEST_DESIGNER du travail %s, essai 2 : %s", t["id"], res.erreur)
        return t

    async def _plan_acceptable(self, t: dict, plan: list[dict]) -> list[dict]:
        """Factory v2 : Hermes OS refuse un plan dont une tâche porte plus de six livrables ou plus de la moitié du
        plan. Le planificateur le refait une fois, avec la raison ; s'il échoue encore, Hermes OS découpe lui-même les
        tâches trop lourdes (`consignes.decouper_plan`) plutôt que de bloquer le travail sur une question de forme."""
        defaut = consignes.defaut_de_plan(plan)
        if not defaut:
            return plan
        publier("plan_refuse", {"travail_id": t["id"], "raison": defaut, "essai": 1})
        regle = (f"Ton plan précédent a été refusé par Hermes OS : {defaut}. Règle : au plus "
                 f"{consignes.MAX_LIVRABLES_PAR_TACHE} livrables par tâche, et aucune tâche ne porte plus de la moitié "
                 "des livrables du plan. Refais le plan en tranches verticales.")
        _, res = await self._role(t, "MISSION_PLANNING", self._donnees(t, contraintes=[*t["contraintes"], regle]),
                                  lecteur=consignes.lire_plan)
        if res.statut == "termine":
            try:
                second = consignes.lire_plan(res.sortie)
                if not consignes.defaut_de_plan(second):
                    return second
                plan = second
            except consignes.SortieIllisible:
                pass
        decoupe = consignes.decouper_plan(plan)
        publier("plan_refuse", {"travail_id": t["id"], "raison": consignes.defaut_de_plan(plan) or defaut,
                                "essai": 2, "decoupe": len(decoupe)})
        return decoupe

    async def _etape_planned(self, t: dict) -> None:
        point = ""
        try:
            point = await asyncio.to_thread(self._checkpoint, t["workspace"], t["id"]) or ""
        except Exception as exc:  # noqa: BLE001 — l'absence se voit au Quality Gate
            logger.warning("point de restauration impossible pour %s : %s", t["id"], exc)
        t = self.store.mettre_a_jour(t["id"], checkpoint=point, cycle=max(1, t["cycle"]))
        if self._fermer_sessions is not None:
            try:
                await self._fermer_sessions(t["id"], [_portee(t["id"], "SPEC_WRITER")])  # le cadrage est fini
            except Exception:  # noqa: BLE001 — la purge d'inactivité reste le filet
                logger.warning("session de cadrage du travail %s non fermée", t["id"], exc_info=True)
        await self._preparer_atelier(t)
        await self._tests_rouges_d_abord(t)
        if await self._poser_le_socle(self.store.lire(t["id"])):
            await self._preparer_atelier(t)  # ses dépendances (requirements.txt, package.json) entrent dans l'atelier
            # Le socle est la base du travail, comme le code d'un dépôt existant : le point de restauration le contient.
            try:
                point = await asyncio.to_thread(self._checkpoint, t["workspace"], t["id"]) or point
            except Exception as exc:  # noqa: BLE001
                logger.warning("point de restauration après le socle impossible pour %s : %s", t["id"], exc)
            self.store.mettre_a_jour(t["id"], checkpoint=point)
        t = self.store.lire(t["id"])
        self._aller(t, Etat.BUILDING, "construction",
                    f"point de restauration {point}" if point else "sans point de restauration")

    async def _poser_le_socle(self, t: dict) -> bool:
        """Le socle que le planificateur a nommé (`socles_projet`), posé sur le projet encore neuf, après le contrôle des tests
        rouges. Rend vrai si des fichiers ont été posés. Jamais bloquant : sans socle, la première tâche écrit tout."""
        from backend.factory import socles_projet

        ch = dict(t.get("changements") or {})
        demande = ch.get("socle") or {}
        if not demande.get("id") or demande.get("pose") or not await asyncio.to_thread(projet_neuf, t["workspace"]):
            return False
        try:
            crees = await asyncio.to_thread(socles_projet.poser, demande["id"], t["workspace"])
        except Exception:  # noqa: BLE001
            logger.warning("socle %s non posé pour %s", demande.get("id"), t["id"], exc_info=True)
            return False
        ch["socle"] = {**demande, "pose": crees}
        self.store.mettre_a_jour(t["id"], changements=ch)
        publier("socle_pose", {"travail_id": t["id"], "socle": demande["id"], "fichiers": crees})
        return bool(crees)

    async def _tests_rouges_d_abord(self, t: dict) -> None:
        """Sur un projet neuf, les tests d'acceptation sont joués avant la première ligne de code : tous doivent échouer.

        Un test qui passe sans code n'affirme rien du projet, et il comptera pourtant parmi les « verts » qui prouvent le
        travail au Quality Gate. Le déterministe le constate (quelques secondes dans l'atelier déjà prêt) ; le concepteur
        relit, une fois. Dans un dépôt existant la règle ne tient pas : des tests y passent à bon droit, ils gardent ce qui
        marche déjà. Ne bloque jamais : sans mesure ou sans correction, le travail continue et le constat reste écrit."""
        tests = self._tests(t)
        if not tests or self._tester_acceptation is None or not await asyncio.to_thread(projet_neuf, t["workspace"]):
            return
        res = await self._jouer_les_tests(t, sorted(tests))
        if not res.get("ran"):
            return
        constat = {"verts": int(res.get("verts") or 0), "rouges": int(res.get("rouges") or 0), "corrige": False}
        if constat["verts"]:
            corrige = await self._arbitrer(
                t, f"{constat['verts']} test(s) passent alors que le projet est vide : aucun code n'existe encore.\n"
                   + str(res.get("output", ""))[-1500:],
                consigne=("Hermes OS a joué tes tests sur le projet vide, avant toute construction. Un test qui passe sans code ne "
                          "prouve rien : il n'importe ni n'exécute le code du projet, ou n'affirme rien d'observable. Trouve ceux qui "
                          "passent, et rends chaque fichier concerné corrigé en entier, même nom, même format, pour que chaque test "
                          "échoue tant que le comportement demandé n'existe pas. Si un test doit vraiment passer sur un projet vide "
                          "(il affirme une absence que la demande exige), rends seulement `AUCUN_TEST: tests justes`.\n"))
            constat["corrige"] = corrige
            if corrige:
                apres = await self._jouer_les_tests(self.store.lire(t["id"]), sorted(self._tests(self.store.lire(t["id"]))))
                if apres.get("ran"):
                    constat["verts_apres"] = int(apres.get("verts") or 0)
        ch = dict(self.store.lire(t["id"]).get("changements") or {})
        ch["acceptation"] = {**(ch.get("acceptation") or {}), "a_vide": constat}
        self.store.mettre_a_jour(t["id"], changements=ch)
        publier("acceptation_a_vide", {"travail_id": t["id"], **constat})

    async def _preparer_atelier(self, t: dict) -> None:
        """Factory v2 : l'atelier est préparé par Hermes OS avant la première ligne de code (venv et outils de test,
        puis ce que le projet déclare). Un atelier qui ne se prépare pas est un défaut d'environnement : le travail
        s'arrête et le dit, aucun modèle n'est lancé contre lui."""
        if self._atelier is None:
            return
        prep = await asyncio.to_thread(self._atelier, t["workspace"], t["projet_id"])
        publier("atelier", {"travail_id": t["id"], "statut": prep.get("statut"), "cause": prep.get("cause", ""),
                            "duree_s": prep.get("duree_s")})
        if prep.get("statut") == "echec":
            raise _Arret(Etat.BLOCKED, "environnement",
                         f"atelier non préparé ({prep.get('cause')}) : {str(prep.get('sortie', ''))[-600:]}")

    async def _classer_et_traiter(self, t: dict, probleme: str, verification: Optional[dict]) -> str:
        """Factory v2 : un échec est classé avant d'être confié à un modèle. Rend le problème à réparer (enrichi de
        sa cause), ou vide quand Hermes OS l'a réglé lui-même ; lève un arrêt typé quand il ne le peut pas."""
        if not probleme:
            return ""
        tests = (verification or {}).get("tests") or {}
        if tests.get("environnement"):
            classe, explication = "environnement", str(tests.get("reason", ""))
        elif tests.get("ran") and tests.get("passed") is False:
            classe, explication = atelier.classer_echec(str(tests.get("output", "")), t["workspace"])
        else:
            return probleme
        publier("echec_classe", {"travail_id": t["id"], "classe": classe, "explication": explication[:300]})
        if classe == "dependance_non_declaree":
            return f"{probleme}\nCause classée par Hermes OS : {explication}"
        if classe != "environnement" or self._atelier is None:
            return probleme
        # L'environnement est le travail de Hermes OS : on réinstalle, on rejoue les tests, et seulement si ça ne
        # suffit pas le travail s'arrête — jamais une réparation de code contre une cause qu'elle ne peut pas toucher.
        prep = await asyncio.to_thread(self._atelier, t["workspace"], t["projet_id"], True)
        if prep.get("statut") != "echec" and self._tester is not None:
            rejeu = await asyncio.to_thread(self._tester, t["workspace"], tests.get("runner") or "pytest", t["projet_id"])
            if rejeu.get("ran") and rejeu.get("passed"):
                publier("echec_classe", {"travail_id": t["id"], "classe": "environnement", "regle": True})
                return ""
        raise _Arret(Etat.BLOCKED, "environnement",
                     f"échec d'environnement que Hermes OS n'a pas pu régler : {explication[:400]}"
                     + (f" ; atelier : {str(prep.get('sortie', ''))[-300:]}" if prep.get("statut") == "echec" else ""))

    async def _etape_building(self, t: dict) -> None:
        await self._preparer_images(t)
        if t["reprises"] == 0:
            rid, donnees, taches = "FACTORY_BUILDER", self._donnees(t), t["plan"]
        else:
            precedent = t["cycle"] - 1
            findings = [f"{e['role']} #{f['n']} : {f['texte']}"
                        for e in self.store.executions(t["id"], cycle=precedent)
                        if e["verdict"] == "CHANGES" for f in e["findings"]]
            echec = (t.get("changements") or {}).get("echec")
            if echec:
                findings.append(f"vérification : {echec}")
            diag = self.store.derniere(t["id"], "FAILURE_DIAGNOSIS", precedent)
            rid, taches = "TARGETED_REPAIR", []
            donnees = self._donnees(t, findings=findings,
                                    diagnostic=diag["sortie"] if diag else "")
        construction: dict[str, Any] = {}
        if t["reprises"] == 0 and (len(taches or []) > 1 or self._tests(t)):
            sortie, verification_cycle, construction = await self._construire_par_tache(t)
            t = self.store.lire(t["id"])
        else:
            _, res = await self._role(t, rid, donnees, taches=taches)
            res = await self._ecrit_puis_arrete(t, res)
            self._bloquer_si_pas_termine(rid, res)
            if rid == "TARGETED_REPAIR" and not porte_qualite.chemins_modifies(res.verification):
                # Une réparation qui n'a modifié aucun fichier est rejouée tout de suite avec ce constat, sans
                # consommer une reprise (premier site de la v2 : la dernière reprise, vide, a laissé le défaut).
                publier("reparation_vide", {"travail_id": t["id"], "cycle": t["cycle"]})
                donnees = self._donnees(t, findings=[*donnees.get("findings", []),
                    "Ta réparation précédente n'a modifié AUCUN fichier : elle ne compte pas. Ouvre le fichier "
                    "désigné par chaque remarque et applique la correction avec `patch`."],
                    diagnostic=donnees.get("diagnostic", ""))
                _, res = await self._role(t, rid, donnees, taches=taches)
                self._bloquer_si_pas_termine(rid, res)
            sortie, verification_cycle = res.sortie, res.verification
        statut, raison = consignes.lire_rapport_construction(sortie)
        if statut == "BLOCKED":
            raise _Arret(Etat.BLOCKED, "information", f"{rid} : {raison}")
        from backend.mission.verification import qualite_de

        # Cumul depuis le point de restauration : la vérification d'une
        # mission ne voit que ses propres écritures, et une réparation
        # effaçait sinon les fichiers du premier cycle de toute la suite
        # (escalade, revues, Quality Gate).
        precedent = (t.get("changements") or {}).get("verification")
        cumule = await asyncio.to_thread(self._mesurer_cumul, t["checkpoint"])
        source = "point_de_restauration"
        if cumule is None:
            cumule = mesure_changements.fusionner(precedent, verification_cycle)
            source = "fusion_des_verifications"
        diff = ""
        if t["checkpoint"]:
            try:
                # Au cycle de réparation, le relecteur de suivi reçoit le diff de la réparation, pas le travail
                # entier qu'il a déjà jugé : le reste est dans le workspace et dans sa revue précédente.
                repares = set(porte_qualite.chemins_modifies(verification_cycle)) if t["reprises"] > 0 else None
                diff = await asyncio.to_thread(self._diff, t["checkpoint"], t["workspace"], cumule,
                                                 *(() if repares is None else (repares,)))
                if repares is not None and diff:
                    diff = (f"# Réparation du cycle {t['cycle']} : {len(repares)} fichier(s) retouché(s) — les autres "
                            "sont inchangés depuis le cycle précédent.\n" + diff)
            except Exception:  # noqa: BLE001 — le relecteur lira le disque
                logger.warning("diff indisponible pour %s", t["id"], exc_info=True)
        changements = {"verification": mesure_changements.avec_cumul(verification_cycle, cumule),
                       "verification_cycle": verification_cycle, "cumul_source": source,
                       "qualite": qualite_de(verification_cycle), "diff": diff,
                       "rapport": statut, "rapport_raison": raison if statut == "ABSENT" else ""}
        # Gardé aux cycles de réparation : la vérification rejuge les livrables des tâches restées en échec.
        construction = construction or (t.get("changements") or {}).get("construction") or {}
        if construction:
            changements["construction"] = {k: construction[k] for k in ("faites", "echouees", "points") if k in construction}
        if (t.get("changements") or {}).get("rendu"):
            changements["rendu"] = t["changements"]["rendu"]  # celui du cycle précédent, jusqu'au prochain
        if (t.get("changements") or {}).get("acceptation"):
            changements["acceptation"] = t["changements"]["acceptation"]
        # La fenêtre H1, les stratégies H2 et la place en file H4 vivent tout le travail, pas un cycle.
        # Ce que l'opérateur a choisi aussi : l'origine se perdait ici, et un travail de Jarvis repris passait pour un des siens.
        for cle in ("h1", "h2", "file", *pilotage.CLES_DURABLES):
            if (t.get("changements") or {}).get(cle):
                changements[cle] = t["changements"][cle]
        t = self.store.mettre_a_jour(t["id"], changements=changements)
        self._aller(t, Etat.VERIFYING, "construction_terminee", f"qualité {changements['qualite']}")

    async def _ecrit_puis_arrete(self, t: dict, res: ResultatRole) -> ResultatRole:
        """Un rôle arrêté « sans écriture » qui a écrit laisse la vérification décider. m3 du 2026-11-07 : code écrit en 7 min, 20 tests
        sur 21 verts au juge, puis un appel de 39 min, et le travail s'est bloqué sans qu'aucun test n'ait été lancé."""
        if not _arrete_sans_ecriture(res):
            return res
        cumul = await asyncio.to_thread(self._mesurer_cumul, t["checkpoint"])
        if not porte_qualite.chemins_modifies(cumul):
            return res
        logger.warning("travail %s : rôle arrêté sans écriture après avoir écrit, la vérification décide", t["id"])
        return replace(res, statut="termine", raison_blocage="", erreur="", verification=cumul,
                       sortie=f"STATUS: READY\n## Résumé\nConstruction arrêtée par Hermes OS : {res.erreur}. La vérification décide.")

    async def _construire_par_tache(self, t: dict) -> tuple[str, Optional[dict], dict[str, Any]]:
        """Le plan tâche par tâche : une mission par tâche, contrôlée sur le disque dès qu'elle rend.

        Carnet (fact_ed71e97f3eca, 2026-10-28) : six tâches dans une seule mission, puis une vérification unique à la
        fin. Un défaut de la première tâche n'apparaissait qu'après les six (~2 h de GPU), et une interruption du
        backend relançait tout le plan. Ici :

        - après chaque tâche, un **contrôle léger** sur ce que la mission a mesuré (tests qui échouent, vérification
          contredite, livrables non écrits) — aucune commande n'est lancée hors de l'agent ;
        - une tâche qui échoue son contrôle reçoit **une** réparation ciblée, tout de suite, avec la cause ;
        - une tâche qui passe pose un **point de restauration** ;
        - l'avancement est gardé dans le travail : après une interruption, la construction reprend à la première
          tâche non faite, pas au début.

        Une tâche encore en échec après sa réparation ne bloque pas la suite (une tâche suivante peut la compléter) :
        elle est notée, et la vérification du travail la rejuge sur l'état final du disque."""
        from backend.mission.verification import qualite_de

        suivi = dict((t.get("changements") or {}).get("construction") or {})
        faites: list[str] = list(suivi.get("faites") or [])
        echouees: dict[str, dict] = dict(suivi.get("echouees") or {})
        points: dict[str, str] = dict(suivi.get("points") or {})
        cumul: Optional[dict] = suivi.get("cumul")
        derniere: Optional[dict] = suivi.get("derniere_verification")
        sortie = suivi.get("derniere_sortie") or ""
        # Revue par lot (opt-in) : `lot` = tâches réussies depuis la dernière relecture + point de restauration du
        # début du lot ; `lots_relus` garde ce qui l'a été, pour ne pas le relire après un redémarrage.
        par_lot = self.registre.revue_par_lot
        taille = max(1, self.registre.revue_par_lot_taille)
        lot: dict[str, Any] = dict(suivi.get("lot") or {"base": t["checkpoint"], "taches": []})
        lots_relus: list[list[str]] = list(suivi.get("lots_relus") or [])

        def persister() -> None:
            nonlocal t
            etat = {"faites": faites, "echouees": echouees, "points": points, "cumul": cumul,
                    "derniere_verification": derniere, "derniere_sortie": sortie[-4000:]}
            if par_lot:
                etat.update(lot=lot, lots_relus=lots_relus)
            ch = dict(t.get("changements") or {})
            ch["construction"] = etat
            t = self.store.mettre_a_jour(t["id"], changements=ch)

        async def relire() -> None:
            nonlocal lot, cumul
            ids = list(lot["taches"])
            cumul, lot = await self._relire_un_lot(t, lot, cumul, derniere, points, len(lots_relus) + 1)
            lots_relus.append(ids)
            persister()

        if faites:
            publier("construction_reprise", {"travail_id": t["id"], "faites": faites})
        # Coupure entre la dernière tâche d'un lot et sa relecture : le lot plein est relu avant de continuer.
        if par_lot and len(lot["taches"]) >= taille:
            await relire()
        for tache in ordre_du_plan(t["plan"]):
            if tache["id"] in faites:
                continue
            seule = {**tache, "depend_de": []}
            noms = acceptation.du_plan(self._tests(t), [*faites, tache["id"]], [x["id"] for x in t["plan"]])
            _, res = await self._role(t, "FACTORY_BUILDER", self._donnees(t), taches=[seule], par_tache=True,
                                      noms_acceptation=noms)
            if _arrete_sans_ecriture(res) and deja_fait_sur_le_disque(tache, t["workspace"], res.verification, meme_si_ecrit=True):
                # Carnet, t5 (fact_964a5dc0666f, 2026-10-30) : `cli/cli.py` et `static/index.html` écrits à 19:25 et 20:17,
                # puis des relectures sans fin jusqu'à l'arrêt « sans écriture ». Les livrables sont là : l'arrêt ne
                # prouve aucun défaut, et le contrôle déterministe de fin de construction (tests, revues) décide.
                logger.warning("tâche %s du travail %s : constructeur arrêté sans écriture, livrables présents — "
                               "la construction continue", tache["id"], t["id"])
                cumul = mesure_changements.fusionner(cumul, res.verification)
                probleme = ""
            elif _coupe_par_le_delai(res) or _arrete_sans_ecriture(res):
                # Carnet (fact_964a5dc0666f, 2026-10-30) : t4 écrivait encore `api/notes.py` (15 ko) quand l'incrément
                # de 30 min a expiré, et le travail s'est bloqué en « service indisponible » ; t6 n'avait rien écrit en
                # 20 min et le travail s'est bloqué de même. Ce qui est écrit reste sur le disque : la réparation le
                # reprend, avec le dernier contrôle de la porte de fin, et compte comme le second essai de l'incrément.
                probleme = (f"la construction a été coupée avant d'avoir rendu ({res.erreur}). Ce qu'elle a écrit est "
                            "sur le disque : ne le relis pas en entier, termine ce qui manque fichier par fichier "
                            "(write_file dès qu'un fichier est prêt), corrige ce que le contrôle signale.")
            else:
                self._bloquer_si_pas_termine("FACTORY_BUILDER", res)
                statut, raison = consignes.lire_rapport_construction(res.sortie)
                if statut == "BLOCKED":
                    raise _Arret(Etat.BLOCKED, "information", f"FACTORY_BUILDER ({tache['id']}) : {raison}")
                cumul = mesure_changements.fusionner(cumul, res.verification)
                probleme = controle_de_tache(tache, res.verification, qualite_de(res.verification), workspace=t["workspace"])
                probleme = await self._classer_et_traiter(t, probleme, res.verification)
            retablis = await asyncio.to_thread(garde_regression.retablir, t["plan"], faites, points, t["workspace"])
            if retablis:
                publier("livrables_retablis", {"travail_id": t["id"], "tache": tache["id"], "fichiers": retablis})
                probleme = (probleme + "\n" if probleme else "") + garde_regression.dire(retablis)
            mesure = await self._jouer_les_tests(t, noms)
            rouge = acceptation.probleme(mesure)
            arbitrages = 0
            if rouge and _part_verte(mesure) >= PART_VERTE_MIN:
                # Presque tout est vert : les rouges restants sont aussi suspects que le code. m2 du 2026-11-06 : un test attendait
                # 42 octets pour une ligne qui en porte 10, et 42 min de construction et de réparation se sont battues contre lui.
                arbitrages = 1
                if await self._arbitrer(t, rouge):
                    t = self.store.lire(t["id"])
                    mesure = await self._jouer_les_tests(t, noms)
                    rouge = acceptation.probleme(mesure)
            if rouge:
                probleme = (probleme + "\n" if probleme else "") + rouge
            elif noms and mesure.get("ran"):
                probleme = ""  # verts : une construction coupée a fini son travail, c'est le disque qui le dit
            essais = 0
            while probleme and essais < (REPARATIONS_MAX if noms else 1):
                essais += 1
                a_reparer = probleme
                rouges_avant = mesure.get("rouges", 0)
                probleme = pieges.enrichir(probleme)
                publier("tache_a_reparer", {"travail_id": t["id"], "tache": tache["id"], "probleme": probleme[:300], "essai": essais})
                _, res = await self._role(t, "TARGETED_REPAIR", self._donnees(
                    t, findings=[f"tâche {tache['id']} ({tache.get('titre', '')}) : {probleme}"], diagnostic=""),
                    taches=[seule], par_tache=True, noms_acceptation=noms)
                if _coupe_par_le_delai(res) or _arrete_sans_ecriture(res):
                    # Carnet (2026-11-01) : la réparation coupée bloquait le travail en « service indisponible » alors que ce
                    # qu'elle avait écrit était sur le disque. Le constat ci-dessous dit où elle en est.
                    probleme = a_reparer
                else:
                    self._bloquer_si_pas_termine("TARGETED_REPAIR", res)
                    cumul = mesure_changements.fusionner(cumul, res.verification)
                    probleme = ""
                retablis = await asyncio.to_thread(garde_regression.retablir, t["plan"], faites, points, t["workspace"])
                if retablis:
                    publier("livrables_retablis", {"travail_id": t["id"], "tache": tache["id"], "fichiers": retablis})
                if not probleme:
                    probleme = controle_de_tache(tache, res.verification, qualite_de(res.verification), repare=True, workspace=t["workspace"])
                    probleme = await self._classer_et_traiter(t, probleme, res.verification)
                mesure = await self._jouer_les_tests(t, noms)
                rouge = acceptation.probleme(mesure)
                # m4 du 2026-11-06 : un test cassé, signalé deux fois par la réparation, a coûté 80 min. Une réparation qui conclut
                # sans faire baisser les rouges est un fait mesuré : son rapport va à l'arbitre, qui décide sur pièces.
                immobile = rouge and arbitrages < ARBITRAGES_MAX and mesure.get("rouges", 0) >= rouges_avant
                if rouge and (not arbitrages or immobile):
                    arbitrages += 1
                    if await self._arbitrer(t, rouge + "\nRapport de la réparation :\n" + str(res.sortie or "")[-1500:]):
                        t = self.store.lire(t["id"])
                        mesure = await self._jouer_les_tests(t, noms)
                        rouge = acceptation.probleme(mesure)
                if rouge:
                    probleme = rouge
                elif noms and mesure.get("ran"):
                    probleme = ""  # la ligne d'arrivée est franchie : le récit de la réparation ne la déplace pas
                if not probleme:
                    try:
                        await asyncio.to_thread(
                            apprentissage.noter_reparation, t["id"], tache["id"], a_reparer,
                            sorted({*((res.verification or {}).get("created") or []), *((res.verification or {}).get("modified") or [])}))
                    except Exception:  # noqa: BLE001 — l'apprentissage ne bloque jamais la construction
                        logger.warning("apprentissage de la réparation %s non noté", tache["id"], exc_info=True)
            if rouge and await self._reprendre_un_test_suspect(t, tache["id"], rouge):
                t = self.store.lire(t["id"])
                mesure = await self._jouer_les_tests(t, noms)
                rouge = acceptation.probleme(mesure)
                probleme = rouge or ""
            part = _part_verte(mesure)
            if probleme:
                echouees[tache["id"]] = {"probleme": probleme[:1500], "livrables": list(tache.get("livrables") or [])}
            if probleme and part < PART_VERTE_MIN:
                # Factory v2 : deux échecs sur le même incrément (construction puis réparation) arrêtent le travail.
                # Continuer construisait les tâches suivantes sur un socle cassé (Carnet, essais 4 et 5) ; l'opérateur
                # est prévenu, et un déblocage reprend à cet incrément, pas au début.
                derniere, sortie = res.verification, res.sortie
                persister()
                raise _Arret(Etat.BLOCKED, "increment_en_echec",
                             f"{tache['id']} ({tache.get('titre', '')}) : échecs répétés — {probleme[:800]}")
            if not probleme:
                echouees.pop(tache["id"], None)
            try:
                points[tache["id"]] = await asyncio.to_thread(
                    self._checkpoint, t["workspace"], f"{t['id']}/{tache['id']}") or ""
            except Exception as exc:  # noqa: BLE001 — un point manquant n'arrête pas la construction
                logger.warning("point de restauration de la tâche %s (%s) impossible : %s", tache["id"], t["id"], exc)
            derniere, sortie = res.verification, res.sortie
            faites.append(tache["id"])
            if par_lot and not probleme:
                lot["taches"] = [*lot["taches"], tache["id"]]
            persister()
            publier("tache_terminee", {"travail_id": t["id"], "tache": tache["id"], "controle": "echec" if probleme else "ok",
                                       "point": points.get(tache["id"], "")})
            if par_lot and len(lot["taches"]) >= taille:
                await relire()
        # Le dernier lot, plus petit, est relu lui aussi.
        if par_lot and lot["taches"]:
            await relire()
        # Les chemins de toutes les tâches ; les tests et le verdict, ceux de la dernière (l'état final du disque).
        verification = {**(derniere or {}), **(cumul or {})} if (derniere or cumul) else None
        return sortie, verification, {"faites": faites, "echouees": echouees, "points": points}

    async def _jouer_les_tests(self, t: dict, noms: list[str]) -> dict[str, Any]:
        """Rétablit les tests touchés, puis joue ceux de `noms` dans l'atelier. `ran` faux : rien n'a pu être mesuré."""
        noms = [n for n in noms if n != acceptation.CONFTEST]  # des fixtures, pas un test : pytest les charge seul
        if not noms or self._tester_acceptation is None:
            return {"ran": False}
        t = self.store.lire(t["id"])  # un arbitrage a pu corriger un test : rétablir l'ancien annulerait sa correction
        touches = await asyncio.to_thread(acceptation.retablir, t["workspace"], self._tests(t))
        if touches:
            publier("acceptation_retablie", {"travail_id": t["id"], "fichiers": touches})
        res = await asyncio.to_thread(acceptation.executer, t["workspace"], noms, t["projet_id"], self._tester_acceptation)
        publier("acceptation_jouee", {"travail_id": t["id"], "verts": res.get("verts"), "rouges": res.get("rouges"),
                                      "passe": res.get("passed"), "raison": res.get("reason", "")})
        return res

    async def _relire_un_lot(self, t: dict, lot: dict, cumul: Optional[dict], derniere: Optional[dict],
                             points: dict[str, str], numero: int) -> tuple[Optional[dict], dict]:
        """Revue par lot : CODE_REVIEW seule sur le diff du lot, puis au plus une réparation ciblée de ses findings.

        Carnet (2026-10-28) : un défaut de conception de la tâche 1 n'était relu qu'après les six tâches. Cette
        relecture est un avis d'étape, pas l'autorité : ses exécutions sont rangées au **cycle 0** (celui de la spécification et du plan), pour ne valoir ni
        verdict « acquis » ni findings ouverts au Quality Gate — les revues finales relisent tout. Une revue sans verdict
        lisible n'arrête pas la construction (les revues finales jugeront) ; elle est publiée telle quelle.
        Rend le cumul mis à jour et le lot suivant, vide, qui part de la fin de celui-ci."""
        from backend.mission.verification import qualite_de

        ids, base = list(lot["taches"]), lot.get("base") or ""
        du_lot = (await asyncio.to_thread(self._mesurer_cumul, base) if base else None) or cumul or {}
        diff = ""
        if base:
            try:
                diff = await asyncio.to_thread(self._diff, base, t["workspace"], du_lot)
            except Exception:  # noqa: BLE001 — le relecteur lira le disque
                logger.warning("diff du lot %s indisponible pour %s", numero, t["id"], exc_info=True)
        tests = (derniere or {}).get("tests")
        donnees = self._donnees(
            t, changements={"créés": ", ".join(du_lot.get("created", [])),
                            "modifiés": ", ".join(du_lot.get("modified", [])),
                            "supprimés": ", ".join(du_lot.get("deleted", [])),
                            "tests": tests.get("summary") if isinstance(tests, dict) else None,
                            "qualité": qualite_de(derniere)},
            **({"diff": f"```diff\n{diff}\n```"} if diff else {}),
            # Sans cette mise en garde, le relecteur reprocherait au lot les tâches du plan pas encore construites.
            revue_precedente=f"Revue d'étape : seules les tâches {', '.join(ids)} sont construites ; ne juge que "
                             "leur code, pas l'absence des tâches suivantes du plan.")
        e, _ = await self._role({**t, "cycle": 0}, "CODE_REVIEW", donnees)
        verdict = e.get("verdict") or "ERREUR"
        findings = [f"CODE_REVIEW (lot {numero}) #{f['n']} : {f['texte']}" for f in e.get("findings") or []
                    if f.get("bloquant", True)]
        reparee = False
        if verdict == "CHANGES" and findings:
            _, rep = await self._role(t, "TARGETED_REPAIR", self._donnees(t, findings=findings, diagnostic=""))
            self._bloquer_si_pas_termine("TARGETED_REPAIR", rep)
            cumul = mesure_changements.fusionner(cumul, rep.verification)
            reparee = True
        publier("lot_relu", {"travail_id": t["id"], "lot": numero, "taches": ids, "verdict": verdict,
                             "findings": len(findings), "reparation": reparee})
        # Le lot suivant part d'ici : le point de sa dernière tâche, ou un nouveau si la réparation a touché le disque.
        point = "" if reparee or not ids else points.get(ids[-1], "")
        if not point:
            try:
                point = await asyncio.to_thread(self._checkpoint, t["workspace"], f"{t['id']}/lot{numero}") or ""
            except Exception as exc:  # noqa: BLE001 — sans point, le lot suivant garde le même départ
                logger.warning("point de restauration du lot %s (%s) impossible : %s", numero, t["id"], exc)
        return cumul, {"base": point or base, "taches": []}

    async def _etape_verifying(self, t: dict) -> None:
        from backend.mission.verification import qualite_de

        ch = dict(t.get("changements") or {})
        chemins = porte_qualite.chemins_modifies(ch.get("verification"))
        du_cycle = porte_qualite.chemins_modifies(ch.get("verification_cycle")) \
            if "verification_cycle" in ch else chemins
        tests = (ch.get("verification") or {}).get("tests") or {}
        jouee: dict[str, Any] = {}
        if ch.get("qualite") == "contredite" and tests.get("ran") and tests.get("passed") is False and self._tests(t):
            # m9 du 2026-11-07 : ces tests dataient de la fin de la réparation, l'arbitrage en avait corrigé un depuis. L'échec
            # périmé a envoyé Saluki 46 min chercher un rouge qui n'existait plus, sur un code qui passait tout. Le disque juge.
            jouee = await self._jouer_les_tests(t, sorted(self._tests(t)))
            if jouee.get("ran") and jouee.get("passed"):
                actuels = {"ran": True, "passed": True, "runner": "acceptation", "exit_code": 0, "output": ""}
                for cle in ("verification", "verification_cycle"):
                    if ch.get(cle):
                        ch[cle] = {**ch[cle], "tests": actuels, "contradicted": False, "verified": True}
                ch["qualite"] = qualite_de(ch.get("verification_cycle") or ch.get("verification"))
                tests = actuels
        if ch.get("qualite") == "contredite":
            ch["echec"] = "la vérification contredit le succès annoncé : " + str(
                (ch.get("verification") or {}).get("summary", ""))
            if tests.get("ran") and tests.get("passed") is False and tests.get("output"):
                # La sortie réelle des tests : le diagnostic part du fait, pas du récit.
                ch["echec"] += f"\nTests ({tests.get('runner', '?')}, code {tests.get('exit_code')}) :\n{tests['output'][-1500:]}"
        elif not chemins:
            ch["echec"] = "aucun changement mesuré sur le disque"
        elif t["reprises"] > 0 and not du_cycle:
            ch["echec"] = "la réparation n'a modifié aucun fichier : les problèmes signalés restent ouverts"
        else:
            manquants = livrables_absents(t["workspace"], (ch.get("construction") or {}).get("echouees") or {})
            if manquants:
                ch["echec"] = "tâches non validées, livrables toujours absents du disque : " + "; ".join(manquants)
            elif cassure := await asyncio.to_thread(lancement.defauts, t["workspace"]):
                ch["echec"] = cassure
        if not ch.get("echec") and self._mesurer_rendu is not None \
                and recettes.classer(t["titre"], t["demande"]).id == "site_statique":
            defauts = await asyncio.to_thread(self._mesurer_rendu, t["workspace"], chemins)
            if defauts:
                # Une mesure exacte n'a pas besoin d'un avis : la revue d'interface ne juge que ce qui passe cette porte.
                ch["echec"] = "défauts mesurés dans le navigateur : " + " ; ".join(defauts[:12])
        if self._tests(t) and "contredite" != ch.get("qualite"):
            res = jouee or await self._jouer_les_tests(t, sorted(self._tests(t)))
            if res.get("ran"):
                ch["acceptation"] = {**ch["acceptation"], "dernier": {k: res.get(k) for k in ("passed", "verts", "rouges")}}
                rouge = acceptation.probleme(res)
                if rouge:
                    ch["echec"] = f"{ch['echec']}\n{rouge}" if ch.get("echec") else rouge
        if not ch.get("echec") and self._essayer is not None:
            # Tests verts et README cohérent n'engagent pas que l'app démarre : on la lance comme l'opérateur la lancera.
            essai = await asyncio.to_thread(self._essayer, t["workspace"], t["projet_id"])
            ch["essai_reel"] = {**essai, "resume": essai_reel.resume(essai)}
            if pb := essai_reel.probleme(essai):
                ch["echec"] = pb
            elif essai.get("ran"):
                # Le README dit comment lancer ce qui vient d'être lancé, rien d'autre (B2) : jamais une commande non essayée.
                await asyncio.to_thread(readme.ecrire, t["workspace"], t["titre"], t["demande"], essai)
        if ch.get("echec"):
            t = self.store.mettre_a_jour(t["id"], changements=ch)
            self._aller(t, Etat.NEEDS_REPAIR, "verification", ch["echec"])
            return
        t = self.store.mettre_a_jour(t["id"], changements=ch)
        self._aller(t, Etat.REVIEWING, "verification", f"{len(chemins)} fichier(s) modifié(s)")

    async def _etape_reviewing(self, t: dict) -> None:
        chemins = porte_qualite.chemins_modifies((t.get("changements") or {}).get("verification"))
        app = revues.applicabilite(chemins, [r.id for r in self.registre.revues()])
        # Factory v2 : la recette borne les revues. Un script n'est pas relu par l'interface, un site par la sécurité
        # d'un serveur qu'il n'a pas : jusqu'à six revues sur trois modèles pour un script, avant.
        recette = recettes.classer(t["titre"], t["demande"])
        _, hors_grille = recettes.grille(recette, [a.role for a in app if a.requis])
        if pilotage.rapide(t):
            hors_grille = [a.role for a in app if a.requis and a.role not in ("CODE_REVIEW", "SECURITY_REVIEW")]
        elif pilotage.court(t):
            # Une seule relecture : le rendu pour une page, le code pour le reste. La sécurité reste, et ne tourne que sur du code sensible.
            requis = [a.role for a in app if a.requis]
            garde = "UI_REVIEW" if recette.id == "site_statique" and "UI_REVIEW" in requis else "CODE_REVIEW"
            hors_grille = [r for r in requis if r not in (garde, "SECURITY_REVIEW")]
        app = [revues.Applicabilite(a.role, False, f"hors de la grille de la recette « {recette.libelle} »")
               if a.role in hors_grille else a for a in app]
        if self._gabarit(t).direct and all(c.lower().endswith(revues.TEXTE_INERTE) for c in chemins):
            app = [revues.Applicabilite(a.role, False, "texte inerte écrit sur demande explicite : le disque suffit") for a in app]
        # Avant tout modèle : ce qu'un outil prouve en une seconde n'est pas cherché à la main par un relecteur.
        mesure = await asyncio.to_thread(analyse_statique.analyser, t["workspace"], chemins)
        # B3 : les dépendances déclarées, par le proxy filtré (6 à 11 s mesurés) ; sans manifeste, rien ne part.
        if self._auditer is not None:
            try:
                audit = await asyncio.to_thread(self._auditer, t["workspace"], t["projet_id"])
                mesure = analyse_statique.avec_dependances(mesure, audit, chemins)
            except Exception:  # noqa: BLE001 — un audit qui casse ne bloque pas un travail : la revue lira le code
                logger.warning("audit des dépendances de %s impossible", t["id"], exc_info=True)
        ch = dict(t.get("changements") or {})
        ch["analyse_statique"] = mesure
        t = self.store.mettre_a_jour(t["id"], changements=ch)
        publier("analyse_statique", {"travail_id": t["id"], "mesure": bool(mesure.get("ran")),
                                     "bugs": len(mesure.get("bugs") or []), "securite": len(mesure.get("securite") or [])})
        # B1 (2026-11-14) : la revue de sécurité ne tourne que sur du code sensible, preuve par les tests ou non. La porte
        # qualité bloque déjà ce qu'un outil prouve (ruff S, audit des dépendances) ; m4 du 2026-11-14 a été bloqué par une
        # revue de sécurité qui bouclait, sur un travail que le juge caché donnait 23/23.
        if any(a.role == "SECURITY_REVIEW" and a.requis for a in app) \
                and not mesure.get("securite") \
                and not await asyncio.to_thread(revues.sensible, t["workspace"], chemins):
            app = [revues.Applicabilite(a.role, False, "aucun motif sensible dans le code modifié ni constat de sécurité des outils")
                   if a.role == "SECURITY_REVIEW" else a for a in app]
        t = self.store.mettre_a_jour(t["id"], applicabilite={a.role: a.en_dict() for a in app})
        requises = [a.role for a in app if a.requis]
        for a in app:
            if not a.requis:
                self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role=a.role,
                                            statut="non_applicable", raison=a.raison)
        reprises = self._verdicts_repris(t, requises)
        # Un verdict déjà rendu dans ce cycle tient : les revues ne touchent pas au workspace
        # (`ecriture_interdite` l'impose), rien n'a changé depuis. Rejeu fact_5fc1b42e3c38 : trois revues
        # sans verdict, deux PASS — débloquer relançait les cinq, ~15 min de GPU pour deux avis acquis.
        acquis = {r: e for r in requises if r not in reprises
                  for e in [self.store.derniere(t["id"], r, t["cycle"])]
                  if e and e["statut"] == "termine" and e["verdict"] in ("PASS", "CHANGES")}
        a_lancer = [r for r in requises if r not in reprises and r not in acquis]
        if "UI_REVIEW" in a_lancer:
            await self._preparer_rendu(t, chemins)
            t = self.store.lire(t["id"])
        # Une à la fois, groupées par modèle. Lancées ensemble (gather), quatre
        # revues à trois modèles se disputaient l'unique place GPU : l'une a
        # été reprise sur un autre modèle et l'a tenue 20 min, les trois autres
        # ont expiré sans verdict (travail fact_725123fcb182, 2026-10-22). Le
        # bail sérialise, mais ne départage pas : l'ordre est à nous.
        resultats = []
        # Le modèle déjà sur la carte d'abord : l'autre ordre le décharge puis le recharge pour rien.
        servi = next((e["modele"].split(", ")[-1] for e in reversed(self.store.executions(t["id"])) if e.get("modele")), "")
        for rid in sorted(a_lancer, key=lambda r: ((m := self._modele_de_revue(r)) != servi, m)):
            resultats.append(await self._revue_avec_nouvel_essai(
                t, rid, self._donnees(t, revue_precedente=self._revue_precedente(t, rid))))
        verdicts = {e["role"]: (e["verdict"] or "ERREUR") for e, _ in resultats}
        verdicts.update({r: "PASS" for r in reprises})
        verdicts.update({r: e["verdict"] for r, e in acquis.items()})
        bloques = [(e, r) for e, r in resultats if r.statut == "bloque"]
        if bloques and not self._prouve(t):
            self._bloquer_si_pas_termine(bloques[0][0]["role"], bloques[0][1])
        invalides = [r for r, v in verdicts.items() if v not in ("PASS", "CHANGES")]
        if invalides and not self._prouve(t):
            # Quatre travaux des 13 et 14 novembre 2026 : une revue muette deux fois de suite, et le travail s'arrêtait ; depuis, il
            # recommençait toute la construction pour obtenir un avis. Le code n'y est pour rien : c'est le relecteur qui change.
            invalides = [r for r in invalides if not await self._revue_par_un_autre(t, r, verdicts)]
        if invalides and self._prouve(t):
            # Site Hermes OS (2026-11-01) : quatre revues de 26 min sans verdict, deux travaux arrêtés là, sites faits. Quand
            # des tests d'acceptation ont prouvé le travail, une revue muette manque d'avis, pas de preuve : elle devient une
            # réserve que l'opérateur lit, jamais un PASS.
            ch = dict(t.get("changements") or {})
            ch["revues_sans_verdict"] = invalides
            publier("revues_sans_verdict", {"travail_id": t["id"], "revues": invalides})
            t = self.store.mettre_a_jour(t["id"], changements=ch)
        elif invalides and "CHANGES" not in verdicts.values():
            if await self._livrer_sans_avis(t, invalides):
                return
            raise _Arret(Etat.BLOCKED, "verdict_invalide",
                         "sans verdict lisible : " + ", ".join(invalides))
        changes = [r for r, v in verdicts.items() if v == "CHANGES"]
        if changes:
            self._aller(t, Etat.NEEDS_REPAIR, "revues", "CHANGES : " + ", ".join(changes))
        else:
            self._aller(t, Etat.AUDITING, "revues", f"{len(requises)} revue(s) PASS")

    @staticmethod
    def _prouve(t: dict) -> bool:
        """Les tests d'acceptation ont tourné sur l'état final, et tous verts."""
        return bool(((t.get("changements") or {}).get("acceptation") or {}).get("dernier", {}).get("passed"))

    @staticmethod
    def _pass_sans_preuve(execution: dict) -> bool:
        """Un PASS dont le prompt ne portait pas le diff et dont le relecteur n'a rien lu : `activite` vide = non mesuré,
        jamais traité comme zéro."""
        c = execution.get("contexte") or {}
        act = c.get("activite") or {}
        return bool(act) and act.get("lectures", 1) == 0 and "diff" not in (c.get("inclus") or [])

    #: Ce qu'on retire du contexte d'une revue rejouée après un dépassement de fenêtre : le facultatif lourd, que
    #: le relecteur peut relire dans le workspace.
    _ALLEGEMENT = ("diff", "images", "rendu", "connaissances", "conventions_projet", "revue_precedente")

    async def _revue_avec_nouvel_essai(self, t: dict, rid: str, donnees: dict[str, Any]) -> tuple[dict, ResultatRole]:
        """Une revue, et une seule seconde chance quand elle n'a pas rendu de verdict lisible.

        Rejeu fact_5fc1b42e3c38 (2026-10-22) : gpt-oss-20b → « didn't answer after 3 attempts… peg-native format »,
        une panne du fournisseur, pas un avis ; Saluki → fenêtre débordée en 7 messages. La panne est **typée**
        (`revues.classer_panne`) et publiée ; après un dépassement de fenêtre le second essai part allégé de son
        facultatif lourd. Un blocage (approbation, ressource) ne se rejoue pas ; une seconde panne arrête le
        travail comme avant."""
        e, res = await self._role(t, rid, donnees)
        if e.get("verdict") == "PASS" and self._pass_sans_preuve(e):
            # Un PASS sans diff dans le prompt et sans une seule lecture ne repose sur rien : rejoué une fois, avec
            # l'ordre d'ouvrir les fichiers. Constaté : une revue d'interface avait conclu sans ouvrir la page.
            logger.warning("revue %s du travail %s : PASS sans diff ni lecture, nouvel essai", rid, t["id"])
            publier("verdict_douteux", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"]})
            donnees = {**donnees, "revue_precedente": (
                "Ta revue précédente a rendu PASS sans ouvrir aucun fichier ni rien exécuter, alors que ce prompt ne "
                "contient pas le diff. Ouvre au moins les fichiers modifiés (read_file) avant de conclure, et cite "
                "ce que tu as vérifié.")}
            return await self._role(t, rid, donnees)
        if res.statut == "bloque" or (e.get("verdict") or "ERREUR") in ("PASS", "CHANGES"):
            return e, res
        code, debut = revues.classer_panne(res.sortie or res.erreur)
        logger.warning("revue %s du travail %s sans verdict lisible (%s %s) : nouvel essai",
                       rid, t["id"], code or "illisible", (res.erreur or debut)[:120])
        publier("panne", {"travail_id": t["id"], "role": rid, "cycle": t["cycle"],
                          "code": code or "illisible", "detail": debut or (res.erreur or "")[:160]})
        if code in ("fenetre_depassee", "boucle_repetition", "delai_depasse"):
            # Une boucle de répétition naît d'un contexte trop lourd pour le modèle, comme un dépassement de fenêtre :
            # le second essai part allégé, et on lui dit de conclure court.
            donnees = {**donnees, **{k: "" for k in self._ALLEGEMENT}}
        if code == "boucle_repetition" or (not code and revues.est_une_annonce(res.sortie)):
            donnees["revue_precedente"] = (
                "Ta revue précédente ne s'est pas terminée : "
                + ("elle est tombée dans une boucle de répétition. " if code else "elle s'est arrêtée sur une annonce (« je vais vérifier… ») sans verdict. ")
                + "Ne répète pas et n'annonce rien : ouvre les fichiers utiles, vérifie chaque critère une fois, puis "
                "termine impérativement par une ligne « VERDICT: PASS » ou « VERDICT: CHANGES » suivie des sections "
                "« ## Findings » et « ## Notes ». Garde la réponse courte.")
        elif not code and res.sortie:
            # m3 du 2026-11-07 : deux fois une revue complète, « ## Findings » et « ## Notes » compris, sans la ligne VERDICT, et le
            # second essai rejouait la même consigne. L'avis existe : il ne reste qu'à le conclure.
            donnees["revue_precedente"] = (
                "Ta revue précédente n'avait pas de ligne « VERDICT: PASS » ou « VERDICT: CHANGES ». Ne relis rien : rends-la de "
                "nouveau, avec cette ligne seule en tête, puis ses sections « ## Findings » et « ## Notes ».\n"
                + res.sortie[-1500:])
        return await self._role(t, rid, donnees)

    async def _revue_par_un_autre(self, t: dict, rid: str, verdicts: dict[str, str]) -> bool:
        """La même revue, une fois, par le premier repli du catalogue. Vrai si elle a rendu un avis, noté dans `verdicts`."""
        from backend.factory import modeles

        servis = tuple(m for e in self.store.executions(t["id"], cycle=t["cycle"]) if e["role"] == rid and e.get("modele")
                       for m in e["modele"].split(", "))
        actuel = self._modele_de_revue(rid)
        autre = modeles.repli_ressource(actuel, essayes=servis) if actuel else None
        if not autre or autre in (actuel, *servis):
            return False
        publier("repli_modele", {"travail_id": t["id"], "role": rid, "de": actuel, "vers": autre, "raison": "revue sans verdict"})
        # Allégé, mais le diff reste : sans lui, un PASS n'aurait rien vu et ne compterait pas.
        allege = dict.fromkeys((k for k in self._ALLEGEMENT if k != "diff"), "")
        e, res = await self._role(t, rid, {**self._donnees(t), **allege}, impose=autre)
        if res.statut == "bloque" or e.get("verdict") not in ("PASS", "CHANGES") or self._pass_sans_preuve(e):
            return False
        verdicts[rid] = e["verdict"]
        return True

    def _modele_de_revue(self, rid: str) -> str:
        """Le modèle d'une revue, pour ranger côte à côte celles qui partagent le même."""
        try:
            from backend.factory import modeles

            return modeles.modele_impose(rid) or modeles.modele_par_defaut(self.registre.role(rid)) or ""
        except Exception:  # noqa: BLE001 — le tri est une optimisation, jamais une cause d'arrêt
            return ""

    def _verdicts_repris(self, t: dict, requises: list[str]) -> list[str]:
        """Après une réparation, une revue spécialisée qui avait rendu PASS
        n'est pas relancée si la réparation n'a touché aucun fichier de son
        périmètre : son verdict du cycle précédent est repris, et tracé. Code
        et sécurité sont toujours relancés — une correction peut introduire
        une régression ou une faille n'importe où."""
        if t["cycle"] <= 1:
            return []
        du_cycle = porte_qualite.chemins_modifies((t.get("changements") or {}).get("verification_cycle"))
        if not du_cycle:
            return []
        touches = {a.role for a in revues.applicabilite(du_cycle, requises) if a.requis}
        repris = []
        for rid in requises:
            if rid in revues.TOUJOURS or rid in touches:
                continue
            avant = self.store.derniere(t["id"], rid, t["cycle"] - 1)
            if not avant or avant["verdict"] != "PASS":
                continue
            e = self.store.ouvrir_execution(
                t["id"], cycle=t["cycle"], role=rid, statut="reporte",
                raison=f"PASS du cycle {t['cycle'] - 1} repris : la réparation n'a modifié "
                       f"aucun fichier de son périmètre ({len(du_cycle)} fichier(s) touché(s))")
            self.store.fermer_execution(e["id"], statut="reporte", verdict="PASS",
                                        mission_id=avant["mission_id"], modele=avant["modele"])
            repris.append(rid)
        return repris

    def _revue_precedente(self, t: dict, rid: str) -> str:
        if t["cycle"] <= 1:
            return ""
        e = self.store.derniere(t["id"], rid, t["cycle"] - 1)
        return e["sortie"] if e and e["statut"] == "termine" else ""

    @staticmethod
    def _cle_finding(rôle: str, texte: str) -> str:
        return rôle + ":" + " ".join(texte.lower().split())[:70]

    def _findings_inchanges(self, t: dict) -> list[str]:
        """Les findings du cycle courant déjà reprochés, mot pour mot, au cycle précédent : la réparation ne les a pas
        traités. Une reprise de plus rejouerait la même erreur ; l'opérateur tranche (ou reformule). Au moins deux
        findings repris et les trois quarts des findings du cycle."""
        if t["cycle"] <= 1:
            return []

        def cles(cycle: int) -> dict[str, str]:
            return {self._cle_finding(e["role"], f["texte"]): f["texte"] for e in self.store.executions(t["id"], cycle=cycle)
                    if e["verdict"] == "CHANGES" for f in e["findings"]}

        actuels, avant = cles(t["cycle"]), cles(t["cycle"] - 1)
        communs = [txt for k, txt in actuels.items() if k in avant]
        return communs if actuels and len(communs) >= 2 and len(communs) / len(actuels) >= 0.75 else []

    async def _livrer_sans_avis(self, t: dict, muettes: list[str]) -> bool:
        """Une revue muette malgré un second essai et un second modèle, sur un travail vérifié sur le disque : l'opérateur le reçoit
        avec cette réserve et tranche. m5 et m11 du 2026-11-13, justes au juge caché, s'arrêtaient là sans rien lui remettre."""
        decision = porte_qualite.sans_avis(verification=(t.get("changements") or {}).get("verification"), muettes=muettes,
                                           checkpoint=t["checkpoint"], statique=(t.get("changements") or {}).get("analyse_statique"))
        return decision is not None and await self._remettre(t, decision)

    async def _livrer_avec_reserves(self, t: dict) -> bool:
        """Reprises épuisées : si seules des remarques non bloquantes restent (interface, parcours, performance) sur
        un travail vérifié sur le disque dont le code et la sécurité sont PASS, l'opérateur reçoit le travail avec la
        liste des réserves (WAITING_APPROVAL) au lieu d'un blocage. Faux quand rien n'est livrable."""
        execs = self.store.executions(t["id"], cycle=t["cycle"])
        verdicts = {e["role"]: e["verdict"] for e in execs if e["verdict"]}
        findings: dict[str, list[str]] = {}
        for e in execs:
            if e["verdict"] == "CHANGES":
                findings[e["role"]] = [f["texte"] for f in e["findings"]]
        decision = porte_qualite.reserves(verification=(t.get("changements") or {}).get("verification"),
                                          verdicts=verdicts, findings=findings, checkpoint=t["checkpoint"])
        return decision is not None and await self._remettre(t, decision)

    async def _remettre(self, t: dict, decision: porte_qualite.Decision) -> bool:
        """Le travail et ses réserves à l'opérateur. Faux sans canal pour lui demander son accord."""
        if self._demander_accord is None:
            return False
        t = self.store.mettre_a_jour(t["id"], decision=decision.en_dict())
        publier("decision", {"travail_id": t["id"], **decision.en_dict()})
        statut, aid = await self._demander_accord(t, decision.en_dict())
        t = self.store.mettre_a_jour(t["id"], approbation_id=aid)
        if statut == "autorisee":
            self._aller(t, Etat.COMPLETED, "approbation", "accord déjà donné")
        elif statut == "refusee":
            raise _Arret(Etat.BLOCKED, "approbation", "Aegis a refusé")
        else:
            self._aller(t, Etat.WAITING_APPROVAL, "reserves", "; ".join(decision.escalade)[:500])
        return True

    async def _etape_needs_repair(self, t: dict) -> None:
        if t["reprises"] >= t["max_reprises"]:
            if await self._livrer_avec_reserves(t):
                return
            ouverts = [e["role"] for e in self.store.executions(t["id"], cycle=t["cycle"])
                       if e["verdict"] == "CHANGES"]
            raise _Arret(Etat.BLOCKED, "reprises_epuisees",
                         f"{t['reprises']} reprise(s) épuisée(s) ; CHANGES ouverts : "
                         + (", ".join(ouverts) or (t.get("changements") or {}).get("echec", "?")))
        await self._arbitrer_les_tests(t)
        t = self.store.lire(t["id"])
        stagnant = self._findings_inchanges(t)
        if stagnant:
            raise _Arret(Etat.BLOCKED, "stagnation",
                         f"les mêmes findings reviennent après la réparation du cycle {t['cycle'] - 1} : "
                         + " ; ".join(stagnant[:3]))
        echecs = [f"{e['role']} : {f['texte']}" for e in self.store.executions(t["id"], cycle=t["cycle"])
                  if e["verdict"] == "CHANGES" for f in e["findings"]]
        if (t.get("changements") or {}).get("echec"):
            echecs.append(t["changements"]["echec"])
        rouges = ((t.get("changements") or {}).get("acceptation") or {}).get("dernier", {}).get("passed") is False
        if pilotage.court(t):
            self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="FAILURE_DIAGNOSIS", statut="non_applicable",
                                        raison="parcours court : le constructeur reprend avec les constats, dans sa session")
        elif rouges:
            # La sortie d'un test dit le fichier, la ligne et l'écart : un modèle ne ferait que la paraphraser.
            self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="FAILURE_DIAGNOSIS", statut="non_applicable",
                                        raison="tests d'acceptation rouges : leur sortie est le diagnostic")
        elif revues.findings_precis(echecs) and not (t.get("changements") or {}).get("echec"):
            # Factory v2 : des remarques qui nomment le fichier, la ligne et la correction se passent de diagnostic.
            self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="FAILURE_DIAGNOSIS", statut="non_applicable",
                                        raison=f"{len(echecs)} remarque(s) de revue déjà précises (fichier, ligne, correction)")
        else:
            _, res = await self._role(t, "FAILURE_DIAGNOSIS", self._donnees(t, echec=echecs))
            self._bloquer_si_pas_termine("FAILURE_DIAGNOSIS", res)
        t = self.store.mettre_a_jour(t["id"], reprises=t["reprises"] + 1, cycle=t["cycle"] + 1)
        self._aller(t, Etat.BUILDING, "reparation", f"reprise {t['reprises']}/{t['max_reprises']}")

    async def _arbitrer_les_tests(self, t: dict) -> None:
        """Un test peut être faux : il est écrit avant le code, par un modèle. Quand une réparation complète n'a pas fait baisser
        le nombre de tests rouges, TEST_DESIGNER relit, une fois, ce qu'il a écrit face à la demande d'origine. Il corrige un
        test qui exige autre chose que la demande, ou confirme ; le constructeur, lui, n'y touche jamais."""
        ch = dict(t.get("changements") or {})
        acc = dict(ch.get("acceptation") or {})
        dernier = acc.get("dernier") or {}
        if t["reprises"] < 1 or dernier.get("passed") is not False or acc.get("arbitre"):
            return
        acc["arbitre"] = True
        ch["acceptation"] = acc
        t = self.store.mettre_a_jour(t["id"], changements=ch)
        await self._arbitrer(t, f"{dernier.get('rouges')} test(s) restent rouges après une réparation.\n" + str(ch.get("echec", "")))

    async def _reprendre_un_test_suspect(self, t: dict, tache: str, rouge: str) -> bool:
        """Les mêmes tests rouges après une stratégie H2 (autre session, autre modèle) : deux constructeurs qui échouent à
        l'identique accusent l'instrument. fact_a7e926fc0d6d (2026-11-15) : trois constructions, deux modèles, toujours
        `test_chemin_base_vient_de_NOTES_DB`, qui voulait un fichier que rien n'avait encore de raison de créer.

        Une fois par tâche, et c'est toujours TEST_DESIGNER qui écrit : le constructeur ne touche jamais à ses tests."""
        ch = dict(t.get("changements") or {})
        acc = dict(ch.get("acceptation") or {})
        noms = strategies.tests_rouges(rouge)
        # Lus dans les transitions, append-only, comme les essais eux-mêmes.
        avant = [strategies.tests_rouges(x.get("detail") or "") for x in self.store.transitions(t["id"]) if x["raison"] == "increment_en_echec"]
        if not noms or not any(noms & a for a in avant) or tache in (acc.get("suspects") or []):
            return False
        ch["acceptation"] = {**acc, "suspects": [*(acc.get("suspects") or []), tache]}
        t = self.store.mettre_a_jour(t["id"], changements=ch)
        return await self._arbitrer(t, rouge, consigne=(
            "Plusieurs constructions séparées, par des sessions ou des modèles différents, échouent toutes sur les mêmes tests : "
            f"{', '.join(sorted(noms))}. Le test est donc le premier suspect. Lis le code du workspace, puis réécris ces tests pour qu'ils "
            "vérifient ce que la demande exige, par son comportement visible : pas un nom de module, un moment de création ou un détail "
            "d'exécution que la demande ne fixe pas. Garde l'exigence, ne la supprime pas. Rends chaque fichier corrigé en entier, même nom, "
            "même format. Si la demande exige vraiment ce que le test vérifie, rends seulement `AUCUN_TEST: tests justes`.\n"))

    async def _arbitrer(self, t: dict, constat: str, consigne: str = "") -> bool:
        """TEST_DESIGNER relit ses tests face à la demande : vrai s'il en a corrigé un. `consigne` remplace la relecture
        des tests rouges (tests verts sur un projet vide)."""
        acc = (t.get("changements") or {}).get("acceptation") or {}
        echec = consigne + constat if consigne else (
            # m9 du 2026-11-11 : un même test exigeait `^0.0.3` vrai pour 0.0.9 et faux pour 0.0.4 ; l'arbitre l'a confirmé
            # « conforme à la demande » sans confronter ses assertions entre elles, et deux réparations s'y sont usées.
            "Commence par la cohérence interne de chaque test rouge : deux assertions d'un même test ne peuvent pas exiger des "
            "résultats incompatibles pour la même règle ; si c'est le cas, le test est faux, corrige-le d'après la demande. "
            "Relis ensuite chaque test rouge face à la demande d'origine, à ses propres données et au code du workspace. S'il exige autre "
                 "chose que la demande, ou si sa valeur attendue ne découle pas de ses données, rends le fichier corrigé en entier, même "
                 "nom, même format. Si les tests sont justes, rends seulement `AUCUN_TEST: tests justes`.\n" + constat)
        # Sa propre session, neuve à chaque fois. m4 du 2026-11-06 : dans la session du cadrage, déjà pleine de la spécification,
        # du plan et des tests, l'arbitrage a atteint 72 000 jetons sur une fenêtre de 64 000 ; la compaction a pris 161 s,
        # sa réponse a été perdue, et le test cassé est resté en place pendant 80 min de réparations.
        n = sum(1 for x in self.store.executions(t["id"]) if x["role"] == "TEST_DESIGNER")
        e, res = await self._role(t, "TEST_DESIGNER", self._donnees(t, echec=echec), lecteur=None,
                                  portee=f"{t['id']}:TEST_DESIGNER:arbitrage-{n}")
        try:
            lu = acceptation.lire(res.sortie) if e["statut"] == "termine" else {"fichiers": {}}
        except acceptation.TestsIllisibles as exc:
            logger.warning("arbitrage du travail %s sans réponse exploitable : %s", t["id"], exc)
            return False
        connus = {n: c for n, c in lu["fichiers"].items() if n in acc.get("fichiers", {})}
        if not connus:
            return False
        await asyncio.to_thread(acceptation.poser, t["workspace"], {"fichiers": connus})
        ch = dict(self.store.lire(t["id"]).get("changements") or {})
        ch["acceptation"] = {**ch["acceptation"], "fichiers": {**ch["acceptation"]["fichiers"], **connus}}
        self.store.mettre_a_jour(t["id"], changements=ch)
        publier("acceptation_arbitree", {"travail_id": t["id"], "fichiers": sorted(connus)})
        return True

    async def _etape_auditing(self, t: dict) -> None:
        execs = self.store.executions(t["id"], cycle=t["cycle"])
        verdicts = {e["role"]: e["verdict"] for e in execs if e["verdict"]}
        app = t.get("applicabilite") or {}
        sans_verdict = list((t.get("changements") or {}).get("revues_sans_verdict") or [])
        requises = [r for r, a in app.items() if a.get("requis") and r not in sans_verdict]
        resume = [f"{r} : {verdicts.get(r, 'absent')}" for r in requises] + \
                 [f"{r} : non applicable — {a.get('raison')}" for r, a in app.items() if not a.get("requis")]
        chemins = porte_qualite.chemins_modifies((t.get("changements") or {}).get("verification"))
        direct = self._gabarit(t).direct and bool(chemins) and all(c.lower().endswith(revues.TEXTE_INERTE) for c in chemins)
        # En rapide, pas de tests écrits exprès : les tests du projet verts et la revue PASS font la preuve.
        rapide = pilotage.rapide(t) and (t.get("changements") or {}).get("qualite") == "verifiee" and verdicts.get("CODE_REVIEW") == "PASS"
        prouve = self._prouve(t) or direct or rapide
        if prouve:
            # L'audit confrontait un récit à des critères : 145 à 417 s par travail. Des tests d'acceptation verts sur l'état final
            # sont la confrontation elle-même, et elle s'est exécutée.
            e = self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="EVIDENCE_AUDIT", statut="non_applicable",
                                            raison=("mode rapide : vérification verte et revue PASS" if rapide else
                                                    "preuve exécutée : tests d'acceptation verts") if not direct
                                            else "texte inerte écrit sur demande explicite : mesuré sur le disque")
            audit = "PASS"
        elif pilotage.court(t):
            # Aucun modèle ne confronte un récit à des critères : une vérification verte et des avis PASS suffisent, sinon l'opérateur tranche.
            net = (t.get("changements") or {}).get("qualite") == "verifiee" and all(verdicts.get(r) == "PASS" for r in requises)
            e = self.store.ouvrir_execution(t["id"], cycle=t["cycle"], role="EVIDENCE_AUDIT", statut="non_applicable",
                                            raison="parcours court : contrôle automatique des preuves"
                                            + ("" if net else ", incomplètes"))
            audit = "PASS" if net else porte_qualite.AUDIT_SANS_RENDU
        else:
            e, res = await self._role(t, "EVIDENCE_AUDIT", self._donnees(
                t, verdicts=resume, validations=t["validations"] or ["(aucune validation dédiée prévue)"]))
            # Muet, illisible ou sans place sur la carte : l'audit manque, le travail non. L'opérateur le reçoit avec cette réserve.
            audit = e["verdict"] if e["verdict"] in ("PASS", "CHANGES") else porte_qualite.AUDIT_SANS_RENDU
        ouverts = [f for x in execs if x["verdict"] == "CHANGES" for f in x["findings"]]
        chemins_decision = porte_qualite.chemins_modifies((t.get("changements") or {}).get("verification"))
        acces = await asyncio.to_thread(porte_qualite.fichiers_acces, t["workspace"], chemins_decision)
        decision = porte_qualite.decider(
            acces=acces,
            verification=(t.get("changements") or {}).get("verification"), revues_requises=requises,
            verdicts=verdicts, findings_ouverts=ouverts, audit=audit,
            checkpoint=t["checkpoint"], specification=t["specification"], prouve=prouve,
            statique=(t.get("changements") or {}).get("analyse_statique"),
            reserves_revues=sans_verdict, accordes=pilotage.accordes(t))
        t = self.store.mettre_a_jour(t["id"], decision=decision.en_dict())
        ch = dict(t.get("changements") or {})
        if prouve and ch.get("qualite") in ("partielle", "non_mesuree"):
            # La porte vient de compter ces preuves : le rapport disait encore « non mesurée » quand le dernier cycle n'avait rien
            # changé (bancs du 2026-12-31).
            ch["qualite"] = "verifiee"
            t = self.store.mettre_a_jour(t["id"], changements=ch)
        publier("decision", {"travail_id": t["id"], **decision.en_dict()})
        if decision.issue == "COMPLETED":
            self._aller(t, Etat.COMPLETED, "quality_gate", decision.raison)
        elif decision.issue == "NEEDS_REPAIR":
            if decision.raison.startswith("analyse statique"):
                # Le réparateur lit `echec` dans ses findings : les constats exacts, fichier et ligne.
                ch = dict(t.get("changements") or {})
                ch["echec"] = decision.raison
                t = self.store.mettre_a_jour(t["id"], changements=ch)
            elif e.get("verdict") == "CHANGES":
                ch = dict(t.get("changements") or {})
                ch["echec"] = "EVIDENCE_AUDIT : " + "; ".join(f["texte"] for f in e["findings"])
                t = self.store.mettre_a_jour(t["id"], changements=ch)
            self._aller(t, Etat.NEEDS_REPAIR, "quality_gate", decision.raison)
        elif decision.issue == "WAITING_APPROVAL":
            if self._demander_accord is None:
                raise _Arret(Etat.BLOCKED, "approbation", "aucun canal d'approbation configuré")
            statut, aid = await self._demander_accord(t, decision.en_dict())
            t = self.store.mettre_a_jour(t["id"], approbation_id=aid)
            if statut == "autorisee":
                self._aller(t, Etat.COMPLETED, "approbation", "accord déjà donné")
            elif statut == "refusee":
                raise _Arret(Etat.BLOCKED, "approbation", "Aegis a refusé")
            else:
                self._aller(t, Etat.WAITING_APPROVAL, "escalade", "; ".join(decision.escalade))
        else:
            raise _Arret(Etat.BLOCKED, decision.raison or "verdict_invalide", decision.raison)
