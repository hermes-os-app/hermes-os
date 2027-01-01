"""Notifications Web Push vers les téléphones appariés (§9.3b).

Hermes OS tourne sans serveur de notification tiers : la clé VAPID qui
signe chaque message est générée une fois sur la machine et n'en sort
jamais. Le téléphone donne son abonnement (`endpoint` + clés publiques du
navigateur) une fois apparié ; l'envoi chiffre pour ce navigateur seul
(RFC 8291, via `pywebpush`) et passe par le service du fournisseur
(Google FCM pour Chrome/Android, Mozilla autopush pour Firefox…) — mais ce
service ne voit jamais le contenu en clair.

**Un observateur du concentrateur d'événements, jamais un second
raisonnement.** `NotificateurPush.on_event` ne fait que traduire un
événement déjà publié (`validation.request`, `mission.completed`,
`execution.failed`, `benchmark.*`) en un titre et un corps ; il ne décide
rien que Hermes OS n'ait déjà décidé. Un appareil sans la portée
correspondante ne reçoit rien — la même matrice qui ferme les routes
(`matrice.py`) ferme les notifications.

**Jamais sur le fil qui publie.** `EventHub.publish` est appelé depuis le
code métier (Kronos, l'exécuteur de mission, Aegis) ; un envoi HTTP vers
un service de push peut prendre plusieurs secondes s'il est lent ou hors
ligne. Chaque notification part donc sur un petit bassin de fils dédié,
jamais sur celui de l'appelant.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid01
from pywebpush import WebPushException, webpush

from backend.mobile.appareils import RegistreAppareils
from backend.mobile.noms import BLOCAGES, pluriel

logger = logging.getLogger(__name__)

# Un sujet de réclamation JWT valide (RFC 8292) : une adresse ou une URL.
# Sans service de courrier ni domaine public ici — l'un ou l'autre ne sert
# qu'à un opérateur de service de push qui voudrait nous contacter.
_SUJET_VAPID = "mailto:hermes-os@localhost"

_vapid_lock = threading.Lock()
_vapid: Optional[Vapid01] = None


def _instance() -> Vapid01:
    global _vapid
    with _vapid_lock:
        if _vapid is None:
            from backend.core import etat

            _vapid = Vapid01.from_file(str(etat.chemin("mobile", "vapid_prive.pem")))
        return _vapid


def cle_publique() -> str:
    """La clé publique VAPID, encodée pour `PushManager.subscribe` côté
    navigateur (point non compressé, base64 URL-safe sans remplissage)."""
    brut = _instance().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(brut).rstrip(b"=").decode()


def remplacer_instance(nouvelle: Optional[Vapid01]) -> None:
    """Pour les tests : une paire de clés jetable, sans toucher au disque."""
    global _vapid
    with _vapid_lock:
        _vapid = nouvelle


# Un événement → (portée requise, titre, corps). `None` : pas de notification.
_Traducteur = Callable[[dict[str, Any]], Optional[tuple[str, str, str, str]]]


def _accord(p: dict[str, Any]) -> tuple[str, str, str, str]:
    quoi = str(p.get("action_type") or "une action")
    return ("approvals", "Hermes demande un accord",
            f"{p.get('description') or f'{quoi} — voir les accords en attente'}"[:300], "accords")


def _mission_terminee(p: dict[str, Any]) -> tuple[str, str, str, str]:
    echecs = int(p.get("failed") or 0)
    if echecs:
        return ("missions", "Mission terminée avec des échecs", f"{pluriel(echecs, 'tâche')} en échec", "missions")
    # « Toutes les tâches ont abouti » s'annonçait aussi quand le disque disait le contraire (2026-12-31).
    from backend import preuves

    preuve = preuves.de_qualite(p.get("qualite"))
    return ("missions", "Mission terminée", f"{preuves.LIBELLES[preuve]}. " + {
        preuves.VERIFIE: "Les contrôles passent.", preuves.PARTIEL: "Une partie seulement a pu être contrôlée.",
        preuves.CONTREDIT: "Ouvre-la : le résultat annoncé n'est pas là."}.get(preuve, "Aucun contrôle n'a pu tourner : regarde le résultat."), "missions")


def _execution_echouee(p: dict[str, Any]) -> tuple[str, str, str, str]:
    raison = str(p.get("reason") or "")
    return ("missions", "Une tâche a échoué", raison or "voir la mission", "missions")


def _banc(titre: str) -> _Traducteur:
    def f(p: dict[str, Any]) -> tuple[str, str, str, str]:
        return ("benchmarks", titre, str(p.get("model") or p.get("suite") or ""), "bancs")
    return f


def _bilan(p: dict[str, Any]) -> str:
    """Fait, testé, non vérifié, en une phrase chacun. Sans la base, le titre suffit."""
    try:
        from backend.factory import pilotage, service

        b = pilotage.bilan(service.orchestrateur().store.lire(str(p.get("travail_id") or "")))
        return f"Fait : {b['fait']}. Testé : {b['teste']}. Non vérifié : {b['non_verifie']}."
    except Exception:  # noqa: BLE001
        return ""


def _travail_factory(p: dict[str, Any]) -> Optional[tuple[str, str, str, str]]:
    """Factory v2 (2026-10-30) : un travail qui s'arrête prévient le téléphone — terminé, bloqué (deux échecs sur un
    incrément, environnement, rien d'écrit depuis 10 min) ou en attente d'un accord. Les autres transitions, non."""
    vers = str(p.get("vers") or "")
    titre = str(p.get("titre") or "Travail de l'Atelier")
    if vers == "COMPLETED":
        return ("missions", "Travail terminé", f"{titre}. {_bilan(p)}".strip()[:300], "missions")
    if vers == "BLOCKED" and p.get("raison") == "ressource":
        return None  # il attend la carte et repart seul (`service.attendre_la_carte`)
    if vers == "BLOCKED":
        return ("missions", "Travail arrêté", f"{titre}. {BLOCAGES.get(str(p.get('raison')), 'Ouvre l’Atelier pour voir pourquoi.')}",
                "accords")
    if vers == "WAITING_APPROVAL":
        return ("approvals", "Un travail attend ton accord", titre, "accords")
    if vers == "PAUSED" and p.get("raison") in ("plan_a_valider", "questions"):
        return ("approvals", "Le plan est prêt" if p["raison"] == "plan_a_valider" else "Une question avant de coder",
                f"{titre}. {str(p.get('detail') or '')}"[:200], "accords")
    return None


# Les mêmes trois signaux que le bandeau du Cockpit mobile (app.js,
# `signaler`) : un accord qui attend, une tâche qui finit, une qui échoue.
def _tache_jarvis(titre: str) -> _Traducteur:
    def f(p: dict[str, Any]) -> tuple[str, str, str, str]:
        return ("missions", titre, str(p.get("objectif") or "")[:120], "missions")
    return f


def _rappel(p: dict[str, Any]) -> tuple[str, str, str, str]:
    return ("chat", "Minuteur" if p.get("genre") == "minuteur" else "Rappel", str(p.get("texte") or "")[:120], "jarvis")


def _reponse_prete(p: dict[str, Any]) -> Optional[tuple[str, str, str, str]]:
    """Le téléphone sonne si plus aucun écran ne suivait la réponse, ou si elle a pris plus de trois minutes."""
    duree = int(p.get("duree_s") or 0)
    if not p.get("seul") and duree < 180:
        return None
    temps = f"{duree // 60} min {duree % 60:02d} s"
    if p.get("statut") == "erreur":
        return ("chat", "La réponse s'est arrêtée", f"après {temps} ; ouvre la conversation pour voir pourquoi", "jarvis")
    return ("chat", "Ta réponse est prête", f"en {temps}", "jarvis")


def _travail_du_chat(p: dict[str, Any]) -> tuple[str, str, str, str]:
    titres = {"fond": "Travail de fond fini", "objectif": "Objectif atteint", "repete": "Demande répétée", "surveille": "C'est arrivé",
              "relecture": "Relecture finie"}
    titre = titres.get(str(p.get("genre")), "Travail fini") if p.get("statut") == "fini" else "Un travail du chat s'est arrêté"
    return ("chat", titre, " · ".join(x for x in (str(p.get("titre") or ""), str(p.get("detail") or "")) if x)[:200], "jarvis")


def _rendu_studio(titre: str) -> _Traducteur:
    def f(p: dict[str, Any]) -> tuple[str, str, str, str]:
        reste = int(p.get("en_attente") or 0)
        minutes = round(float(p.get("duree_s") or 0) / 60)
        detail = str(p.get("raison") or "")[:120] if titre.endswith("échec") else f"{minutes} min" if minutes else ""
        suite = f"encore {reste} en file" if reste else "file terminée"
        return ("missions", titre, " · ".join(x for x in (str(p.get("identifiant") or ""), detail, suite) if x), "accueil")
    return f


_TRADUCTEURS: dict[str, _Traducteur] = {
    "ecrans.audit.pire": lambda p: ("missions", "Un écran de Hermes OS s'est dégradé",
                                    f"{str(p.get('premier') or '')[:110]}" + (f", et {int(p['nombre']) - 1} autre(s)" if int(p.get("nombre") or 1) > 1 else ""), "accueil"),
    "bilan.semaine.pret": lambda p: ("missions", "Ta semaine avec Hermes", str(p.get("premier") or "")[:120], "accueil"),
    # La nuit, le verdict attend le briefing.
    "candidats.essai.fini": lambda p: None if p.get("nuit") else ("missions", f"Essai de {p.get('sujet') or 'modèle'}", str(p.get("verdict") or "")[:120], "accueil"),
    "studio.rendu.termine": _rendu_studio("Rendu terminé"),
    "studio.rendu.echoue": _rendu_studio("Rendu en échec"),
    "jarvis.rappel.echu": _rappel,
    "chat.reponse.prete": _reponse_prete,
    "chat.travail.fini": _travail_du_chat,
    "amelioration.finie": lambda p: ("missions", {"installee": "Hermes OS s'est amélioré", "annulee": "Amélioration retirée"}.get(
        str(p.get("etat")), "Amélioration non installée"), f"{p.get('titre') or ''}" + (f" : {str(p['raison'])[:90]}" if p.get("raison") else ""), "accueil"),
    "jarvis.tache.terminee": _tache_jarvis("Hermes a terminé"),
    "jarvis.tache.partielle": _tache_jarvis("Hermes a terminé, en partie"),
    "jarvis.tache.echouee": _tache_jarvis("La tâche de Hermes a échoué"),
    "validation.request": _accord,
    "approval.requested": _accord,
    "security.validation.requested": _accord,
    "mission.completed": _mission_terminee,
    "execution.failed": _execution_echouee,
    "factory.travail.transition": _travail_factory,
    "benchmark.completed": _banc("Banc terminé"),
    "benchmark.failed": _banc("Banc en échec"),
}


class NotificateurPush:
    """Un observateur synchrone pour `EventHub.ajouter_observateur` — voir
    le module pour pourquoi l'envoi ne peut pas se faire sur ce fil."""

    def __init__(self, registre: RegistreAppareils) -> None:
        self._registre = registre
        self._bassin = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push-mobile")

    def on_event(self, event_type: str, payload: dict[str, Any]) -> None:
        traduire = _TRADUCTEURS.get(event_type)
        if traduire is None:
            return
        trouve = traduire(payload)
        if trouve is None:
            return
        portee, titre, corps, vue = trouve
        if os.name == "nt":
            # Sans téléphone apparié, l'heure d'un rappel passait en silence : le PC le dit aussi (2026-12-28).
            from backend.core import bureau_windows as pc

            if event_type not in pc.PAS_SUR_LE_PC:
                rappel = event_type == "jarvis.rappel.echu"
                self._bassin.submit(pc.avis, titre, corps, vue="quotidien" if rappel else pc.VUES.get(vue, ""), reste=rappel)
        demande = (str(payload.get("approbation_id") or ""), str(payload.get("action") or ""))
        if event_type == "execution.waiting_approval" and demande[0]:
            self._bassin.submit(self._diffuser, portee, titre, corps, vue, "", demande)
        else:
            self._bassin.submit(self._diffuser, portee, titre, corps, vue)

    def diffuser(self, portee: str, titre: str, corps: str, vue: str, seulement: str = "") -> None:
        self._bassin.submit(self._diffuser, portee, titre, corps, vue, seulement)

    def _diffuser(self, portee: str, titre: str, corps: str, vue: str, seulement: str = "",
                  demande: tuple[str, str] = ("", "")) -> None:
        from backend.mobile.accord_direct import cle_pour

        for appareil, abonnement in self._registre.abonnes_push():
            if appareil.id != seulement if seulement else portee not in appareil.portees:
                continue
            try:
                cle = cle_pour(demande[0], appareil.id, demande[1]) if demande[0] else ""
                charge = json.dumps({"titre": titre, "corps": corps, "vue": vue, **({"cle": cle} if cle else {})})
                # L'instance directement : une chaîne attendrait un DER
                # base64url, pas le PEM que `py_vapid` produit lui-même.
                webpush(subscription_info=abonnement, data=charge,
                        vapid_private_key=_instance(),
                        vapid_claims={"sub": _SUJET_VAPID}, ttl=3600)
            except WebPushException as exc:
                code = exc.response.status_code if exc.response is not None else None
                if code in (404, 410):
                    # Le navigateur a abandonné cet abonnement (PWA
                    # désinstallée, données effacées) : il ne reviendra pas.
                    self._registre.retirer_push(appareil.id)
                else:
                    logger.warning("push refusé pour %s (%s) : %s", appareil.id[:8], code, exc)
            except Exception:
                logger.exception("envoi push en échec pour %s", appareil.id[:8])

    def arreter(self) -> None:
        self._bassin.shutdown(wait=False)


JOURS_D_AVIS = (7, 1)


def avertir_des_expirations(registre: RegistreAppareils, envoyer: Callable[[str, str], None],
                            maintenant: Optional[float] = None) -> list[str]:
    """Une fois par jour : un appairage qui meurt en silence coupe Jarvis, les accords et les avis de rendu. Ouvrir
    l'application suffit à le prolonger. Rend les noms avertis."""
    instant = time.time() if maintenant is None else maintenant
    avertis = []
    for a in registre.lister():
        if not a.actif or a.expire_a is None:
            continue
        jours = math.ceil((a.expire_a - instant) / 86400.0)
        if jours in JOURS_D_AVIS:
            quand = "demain" if jours == 1 else f"dans {jours} jours"
            envoyer("Appairage bientôt fini", f"« {a.nom} » : ouvre l'application Hermes avant qu'il expire {quand}.")
            avertis.append(a.nom)
    return avertis


async def boucle_expirations(registre: RegistreAppareils) -> None:
    while True:
        try:
            if _notificateur is not None:
                n = _notificateur
                avertir_des_expirations(registre, lambda t, c: n.diffuser("chat", t, c, "appareil"))
        except Exception:  # noqa: BLE001 — un avis manqué ne doit pas arrêter les suivants
            logger.exception("avis d'expiration en échec")
        await asyncio.sleep(86400.0)


_notificateur: Optional[NotificateurPush] = None
# Réentrant : `demarrer` appelle `arreter` sous le même verrou.
_lock = threading.RLock()


def demarrer(registre: RegistreAppareils) -> NotificateurPush:
    """Attache l'observateur au concentrateur d'événements. Idempotent :
    un second appel (rechargement à chaud) retire d'abord l'ancien."""
    global _notificateur
    from backend.core.event_hub import get_event_hub

    with _lock:
        arreter()
        _notificateur = NotificateurPush(registre)
        get_event_hub().ajouter_observateur(_notificateur.on_event)
        return _notificateur


def arreter() -> None:
    global _notificateur
    from backend.core.event_hub import get_event_hub

    with _lock:
        if _notificateur is not None:
            get_event_hub().retirer_observateur(_notificateur.on_event)
            _notificateur.arreter()
            _notificateur = None
