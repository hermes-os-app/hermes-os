"""Assembler l'orchestrateur de production et le faire tourner.

Un seul orchestrateur par processus (il garde la liste des travaux qu'il
déroule : c'est ce qui empêche une double exécution). Les branchements sont
ceux du reste de Hermes OS, sans copie :

- exécution d'un rôle : `ExecuteurParMission` (moteur de missions partagé) ;
- point de restauration : `checkpoints.checkpoint.prendre` (git ou copie
  vérifiée, choisi une fois) ;
- approbation : `porte_execution.accord_ou_demande`, genre `factory` — la
  décision de l'opérateur revient par `runs/suite_des_accords`.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from backend.factory import jalons, lancement, memoire, vision
from backend.factory.execution import ExecuteurParMission
from backend.factory.orchestrateur import Orchestrateur
from backend.factory.store import StoreFactory

logger = logging.getLogger(__name__)

GENRE_ACCORD = "factory"
ACTION_ACCORD = "factory_integration"

_orchestrateur: Orchestrateur | None = None
_programmes: jalons.Programmes | None = None
_taches: dict[str, asyncio.Task] = {}


def prendre_checkpoint(workspace: str, tid: str) -> str:
    from backend.checkpoints import checkpoint

    # `travail/tâche` : le point posé après une tâche réussie (`Orchestrateur._construire_par_tache`).
    motif = f"Software Factory {tid} : tâche réussie" if "/" in tid else f"Software Factory {tid} : avant construction"
    return checkpoint.prendre(workspace, motif=motif).identifiant


async def demander_accord(travail: dict, decision: dict) -> tuple[str, str]:
    from backend.security import porte_execution

    escalade = "; ".join(decision.get("escalade") or []) or decision.get("raison", "")
    porte = await asyncio.to_thread(
        porte_execution.accord_ou_demande, cle=travail["id"], genre=GENRE_ACCORD,
        action_type=ACTION_ACCORD, cible=travail["workspace"],
        description=f"Intégrer le travail Software Factory « {travail['titre']} »",
        raison=escalade, project_id=travail["projet_id"] or None)
    return porte.issue, porte.approbation_id


def statut_accord(approbation_id: str) -> str:
    """La file Aegis traduite : `approuvee | refusee | en_attente | inconnue`."""
    from backend.security import porte_execution

    d = porte_execution.statut_de(approbation_id)
    if not d:
        return "inconnue"
    statut = str(d.get("status"))
    if statut == "approved":
        # L'accord se consomme, comme à la porte d'une mission : la file
        # montre alors qu'il a servi, pas seulement qu'il a été donné.
        # Pas `accord_ou_demande` : un accord périmé y déposerait une seconde
        # demande au lieu de dire qu'il a expiré.
        from backend.security import approvals

        with porte_execution._session() as session:
            consomme = approvals.consume_approval(
                session, action_type=ACTION_ACCORD, target_path=d.get("target_path"),
                description=str(d.get("description") or ""),
                discriminants={"execution": str(d.get("task_id") or "")})
        return "approuvee" if consomme is not None else "expiree"
    if statut == "used":
        return "approuvee"
    if statut == "refused":
        return "refusee"
    return "expiree" if d.get("expired") else "en_attente"


async def fermer_sessions(tid: str, portees: list[str]) -> None:
    """Fermer les sessions ACP d'un travail clos (clé `travail:<portée>`).
    Une clé absente ne fait rien ; une erreur n'empêche pas la suivante."""
    from backend.ral.adapters import sessions_de_mission

    reg = sessions_de_mission.registre()
    for portee in portees:
        try:
            await reg.fermer(f"travail:{portee}")
            await reg.fermer_prefixe(f"travail:{portee}:")  # les sessions par tâche d'un plan
        except Exception:  # noqa: BLE001 — la purge d'inactivité reste le filet
            logger.warning("session travail:%s non fermée", portee, exc_info=True)


def _apres_terminal(tid: str) -> None:
    """Un travail est clos : sa leçon entre en mémoire, puis son programme (s'il
    est le jalon de l'un) passe au jalon suivant. Dans cet ordre : le jalon
    suivant relit la mémoire."""
    memoire.enregistrer(orchestrateur().store, tid)
    programmes().avancer_pour_travail(tid)


def _chemin_vu_par_l_agent(workspace: str) -> str:
    """`/workspace` quand les outils de l'agent tournent dans le conteneur
    isolé, le chemin hôte sinon."""
    from backend.ral.adapters.lanceur_agent import fichiers_dans_le_conteneur

    if fichiers_dans_le_conteneur():
        from config.hooks.terminal_isole import MONTAGE

        # Pas `/workspace` seul : le planificateur le recopiait dans les
        # livrables (`/workspace/convertir.py`) et le manifeste, qui compare au
        # disque de l'hôte, les déclarait manquants.
        return (f". (la racine du projet est ton répertoire de travail, monté sur {MONTAGE} ; "
                "écris tous les chemins — livrables, commandes — relatifs à cette racine)")
    return workspace


def _connaissances_du_travail(store: StoreFactory):
    def lire(travail: dict[str, Any]) -> str:
        texte = memoire.connaissances(travail)
        try:
            reproches = memoire.reproches_recurrents(store, travail)
        except Exception:  # noqa: BLE001 — un segment facultatif ne bloque jamais un rôle
            logger.warning("reproches récurrents illisibles pour %s", travail.get("id"), exc_info=True)
            reproches = []
        if reproches:
            texte = (texte + "\n" if texte else "") + (
                "Déjà reproché par les revues aux travaux récents de ce projet — évite-le d'emblée : "
                + " ; ".join(reproches))
        return texte
    return lire


def _preparer_atelier(workspace: str, projet_id: str, forcer: bool = False) -> dict[str, Any]:
    """L'atelier d'un travail (Factory v2) : créé au premier passage, puis préparé (`factory/atelier.py`)."""
    from backend.factory import atelier

    atelier.initialiser(workspace)
    return atelier.preparer(workspace, projet_id or None, forcer=forcer)


def _tester_dans_l_atelier(workspace: str, runner: str, projet_id: str) -> dict[str, Any]:
    from backend.factory import atelier

    return atelier.tester(workspace, runner, projet_id or None)


def _auditer_dependances(workspace: str, projet_id: Optional[str]) -> dict[str, Any]:
    from backend.factory import atelier

    return atelier.auditer(workspace, projet_id or None)


def _essai_reel(workspace: str, projet_id: Optional[str]) -> dict[str, Any]:
    from backend.factory import essai_reel

    return essai_reel.essayer(workspace, projet_id or None)


def _tester_acceptation(workspace: str, noms: list[str], projet_id: Optional[str]) -> dict[str, Any]:
    from backend.factory import atelier

    return atelier.tester_acceptation(workspace, noms, projet_id)


def orchestrateur() -> Orchestrateur:
    global _orchestrateur
    if _orchestrateur is None:
        store = StoreFactory()
        _orchestrateur = Orchestrateur(store, ExecuteurParMission(),
                                       checkpoint=prendre_checkpoint,
                                       demander_accord=demander_accord,
                                       statut_accord=statut_accord,
                                       fermer_sessions=fermer_sessions,
                                       apres_terminal=_apres_terminal,
                                       connaissances=_connaissances_du_travail(store),
                                       chemin_vu_par_l_agent=_chemin_vu_par_l_agent,
                                       images=vision.decrire_images,
                                       rendu=vision.decrire_rendu,
                                       atelier=_preparer_atelier,
                                       tester=_tester_dans_l_atelier,
                                       tester_acceptation=_tester_acceptation,
                                       mesurer_rendu=lancement.mesurer_rendu,
                                       auditer=_auditer_dependances,
                                       essayer=_essai_reel)
    return _orchestrateur


SANS_MODELE_PRINCIPAL = "L'Atelier demande le modèle principal, qui n'est pas installé. Garde, Services, « État de l'installation » dit si ce PC peut l'avoir."


def ouvrir_travail(*, titre: str, demande: str, projet_id: str, workspace: str,
                   criteres: list[str], contraintes: list[str], demarrer: bool = True,
                   sur_branche: Optional[bool] = False, origine: str = "operateur",
                   options: Optional[dict[str, Any]] = None, suite_de: str = "", jumeau: str = "") -> dict[str, Any]:
    """Créer (et lancer) un travail — le chemin unique des routes, du langage
    naturel et des jalons. Un seul travail ouvert par projet : deux dans le
    même workspace se marchent dessus, la vérification avant/après de l'un
    compterait les écritures de l'autre."""
    from backend.factory.etats import TERMINAUX, Etat
    from backend.factory.evenements import publier
    from backend.factory.roles import registre
    from backend.runs.reconciliation import empreinte_du_processus

    from backend.diagnostic import installation_legere
    from backend.factory import fusion
    from backend.factory.orchestrateur import projet_neuf

    if installation_legere():
        # « Commencer léger » : le petit modèle n'a pas la place des outils de l'agent. Le travail partait quand même, préparait son atelier cinq
        # minutes, puis essayait un à un des modèles absents du PC (Windows neuf, 2027-01-01).
        raise ValueError(SANS_MODELE_PRINCIPAL)
    store = orchestrateur().store
    if sur_branche is None:
        # Un dépôt qui a déjà du code : la branche de l'opérateur n'est jamais touchée sans son clic.
        sur_branche = fusion.est_depot_existant(workspace) and not projet_neuf(workspace)
    suivi = store.lire(suite_de) if suite_de else None
    isole = bool(sur_branche) or suivi is not None and fusion.etat_de(suivi["workspace"], suite_de) is not None
    # Deux travaux dans le même dossier se marchent dessus ; chacun sur sa branche, non : le suivant n'attend pas qu'on accorde le premier.
    actif = next((t for t in store.lister(limite=1000)
                  if t["projet_id"] == projet_id and Etat(t["statut"]) not in TERMINAUX
                  and not (isole and fusion.etat_de(t["workspace"], t["id"]) is not None)), None)
    if actif is not None:
        raise jalons.ProjetOccupe(actif["id"])
    if sur_branche:
        if not fusion.est_depot_existant(workspace):
            raise ValueError("« dépôt existant » demandé, mais le projet n'est pas un dépôt git avec au moins un commit")
    t = store.creer(titre=titre, demande=demande, projet_id=projet_id, workspace=workspace,
                    criteres=[c.strip() for c in criteres if c.strip()],
                    contraintes=[c.strip() for c in contraintes if c.strip()],
                    max_reprises=registre().max_reprises, proprietaire=empreinte_du_processus())
    if suivi is not None and fusion.adopter(suivi["workspace"], suite_de, t["id"]):
        t = store.mettre_a_jour(t["id"], workspace=suivi["workspace"])
    elif sur_branche:
        # Le travail ne touche jamais la branche de l'opérateur : il tourne dans son worktree, fusionné au clic (A4).
        t = store.mettre_a_jour(t["id"], workspace=fusion.preparer(workspace, t["id"])["worktree"])
    publier("travail_cree", {"travail_id": t["id"], "titre": t["titre"], "projet_id": t["projet_id"]})
    # H4 : l'origine voyage avec le travail ; `lancer` garde sa signature d'un argument
    durable = {"origine": origine if origine != "operateur" else "", "options": {k: v for k, v in (options or {}).items() if v},
               "suite_de": suite_de, "jumeau": jumeau}
    if any(durable.values()):
        t = store.mettre_a_jour(t["id"], changements={**(t.get("changements") or {}), **{k: v for k, v in durable.items() if v}})
    if demarrer:
        lancer(t["id"])
    return store.lire(t["id"])


def programmes() -> jalons.Programmes:
    global _programmes
    if _programmes is None:
        _programmes = jalons.Programmes(orchestrateur().store, ouvrir_travail=ouvrir_travail,
                                        lancer=lancer)
    return _programmes


def _occupe(sauf: str = "") -> bool:
    return any(k != sauf and not v.done() for k, v in _taches.items())


def lancer(tid: str, origine: str = "") -> bool:
    """Dérouler le travail en tâche de fond. `False` s'il tourne déjà, ou s'il attend dans la file (H4)."""
    from backend.factory import file_travaux
    from backend.factory.evenements import publier

    orch = orchestrateur()
    tache = _taches.get(tid)
    if orch.actif(tid) or (tache is not None and not tache.done()):
        return False
    t = orch.store.lire(tid)
    ch = dict(t.get("changements") or {})
    if _occupe(tid):
        if not ch.get("file"):
            ch["file"] = file_travaux.entree(origine or ch.get("origine") or "operateur")
            orch.store.mettre_a_jour(tid, changements=ch)
            publier("file", {"travail_id": tid, "origine": ch["file"]["origine"], "en_attente": True})
        return False
    if ch.pop("file", None) is not None:
        orch.store.mettre_a_jour(tid, changements=ch)
        publier("file", {"travail_id": tid, "en_attente": False})
    _taches[tid] = asyncio.get_running_loop().create_task(_derouler(tid), name=f"factory:{tid}")
    return True


async def _derouler(tid: str) -> None:
    from backend.embeddings.client import ceder

    ceder(f"factory:{tid}", True)
    try:
        await orchestrateur().derouler(tid)
    except Exception:  # noqa: BLE001 — l'orchestrateur bloque lui-même ; ceci est le filet
        logger.exception("travail factory %s : déroulement interrompu", tid)
    finally:
        ceder(f"factory:{tid}", False)
        _taches.pop(tid, None)
        suivant_de_la_file()
        attendre_la_carte(tid)


#: Un refus de place n'est pas un échec : la carte sert à autre chose. Le 2026-12-23, un travail presque fini a attendu 1 h 53 qu'on
#: clique « Débloquer » sur une carte redevenue libre.
ATTENTE_CARTE_S = 300.0
ATTENTES_CARTE_MAX = 48
_attentes: dict[str, asyncio.Task] = {}


def attendre_la_carte(tid: str, delai: float | None = None) -> bool:
    """Réessaie seul un travail arrêté faute de place, toutes les 5 min pendant 4 h. Faux si ce n'est pas ce qui l'arrête."""
    store = orchestrateur().store
    try:
        t = store.lire(tid)
        if t["statut"] != "BLOCKED" or t["raison_blocage"] != "ressource":
            return False
        essais = sum(1 for x in store.transitions(tid) if x["raison"] == "debloque" and x["detail"].startswith(REPRISE_CARTE))
    except Exception:  # noqa: BLE001 — travail supprimé entre-temps
        return False
    if essais >= ATTENTES_CARTE_MAX or (tid in _attentes and not _attentes[tid].done()):
        return False

    async def plus_tard() -> None:
        await asyncio.sleep(ATTENTE_CARTE_S if delai is None else delai)
        _attentes.pop(tid, None)
        actuel = store.lire(tid)
        if actuel["statut"] == "BLOCKED" and actuel["raison_blocage"] == "ressource":
            orchestrateur().debloquer_sans_note(tid, REPRISE_CARTE)
            lancer(tid)

    _attentes[tid] = asyncio.get_running_loop().create_task(plus_tard(), name=f"factory-attente:{tid}")
    return True


REPRISE_CARTE = "reprise automatique : nouvel essai de place sur la carte"


# ── Les travaux programmés ───────────────────────────────────────────────

_horloge: asyncio.Task | None = None


async def _surveiller_les_programmations() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            lancer_les_dues()
        except Exception:  # noqa: BLE001 — une programmation illisible n'arrête pas les autres jours
            logger.exception("travaux programmés : passage en échec")


def lancer_les_dues(maintenant: Any = None) -> list[str]:
    from datetime import datetime

    from backend.factory import pilotage
    from backend.projects.store import authorized_root

    maintenant, ouverts = maintenant or datetime.now(), []
    for p in pilotage.dues(maintenant):
        # Noté avant de lancer : un refus ne se réessaie pas chaque minute pendant une heure.
        pilotage.modifier_programmation(p["id"], dernier=maintenant.strftime("%Y-%m-%d"), raison="")
        try:
            racine = authorized_root(p["projet_id"])
            if not racine:
                raise ValueError("projet inconnu ou non autorisé")
            t = ouvrir_travail(titre=p["titre"], demande=p["demande"], projet_id=p["projet_id"], workspace=racine, criteres=[],
                               contraintes=[], sur_branche=None, origine="programme", options={"rapide": p["rapide"], "plan": "jamais"})
            pilotage.modifier_programmation(p["id"], travail=t["id"])
            ouverts.append(t["id"])
        except Exception as exc:  # noqa: BLE001
            pilotage.modifier_programmation(p["id"], raison=f"non lancé : {exc}"[:300])
            logger.warning("travail programmé %s non lancé : %s", p["id"], exc)
    return ouverts


def demarrer_l_horloge() -> None:
    """Au démarrage du backend : les programmations, et les travaux qui attendaient la carte quand il s'est arrêté."""
    global _horloge
    if _horloge is None or _horloge.done():
        _horloge = asyncio.get_running_loop().create_task(_surveiller_les_programmations(), name="factory-programmations")
    import time

    for t in orchestrateur().store.lister(limite=200):
        if t["statut"] == "BLOCKED" and t["raison_blocage"] == "ressource" and time.time() - float(t["modifie_le"]) < REPRISE_AUTO_AGE_MAX_S:
            attendre_la_carte(t["id"])


def arreter_l_horloge() -> None:
    for tache in (_horloge, *_attentes.values()):
        if tache is not None:
            tache.cancel()


def suivant_de_la_file() -> Optional[str]:
    """H4 : la place se libère, le premier travail de la file part. Un travail devenu terminal en attendant en sort."""
    from backend.factory import file_travaux
    from backend.factory.etats import TERMINAUX, Etat

    if _occupe():
        return None
    store = orchestrateur().store
    for t in file_travaux.en_attente(store.lister(limite=1000)):
        if Etat(t["statut"]) in TERMINAUX:
            ch = dict(t.get("changements") or {})
            ch.pop("file", None)
            store.mettre_a_jour(t["id"], changements=ch)
            continue
        try:
            if lancer(t["id"]):
                return t["id"]
        except RuntimeError:  # hors boucle (tests synchrones) : rien ne part
            return None
    return None


def file_d_attente() -> list[dict[str, Any]]:
    from backend.factory import file_travaux

    return [{"id": t["id"], "titre": t["titre"], "statut": t["statut"], **t["changements"]["file"]}
            for t in file_travaux.en_attente(orchestrateur().store.lister(limite=1000))]


def reordonner_file(ordre: list[str]) -> list[dict[str, Any]]:
    from backend.factory import file_travaux

    store = orchestrateur().store
    travaux = store.lister(limite=1000)
    rangs = file_travaux.reordonner(travaux, ordre)
    for t in travaux:
        if t["id"] in rangs:
            ch = dict(t["changements"])
            ch["file"] = {**ch["file"], "rang": rangs[t["id"]]}
            store.mettre_a_jour(t["id"], changements=ch)
    return file_d_attente()


def apres_decision(tid: str) -> dict[str, Any]:
    """Appelé quand l'opérateur tranche une demande `factory:<tid>`."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return {"suite": "sans_boucle", "travail_id": tid}
    asyncio.get_running_loop().create_task(orchestrateur().apres_approbation(tid))
    return {"suite": "relecture", "travail_id": tid}


def reconcilier() -> list[str]:
    bloques = orchestrateur().store.reconcilier()
    # Après les travaux : un jalon dont le travail vient d'être bloqué
    # `interrompu` n'avance pas, un jalon clos pendant l'arrêt oui.
    programmes().reconcilier()
    return bloques


#: Combien de fois un même travail est repris seul après un arrêt du backend : au-delà, c'est une boucle de plantages,
#: et l'opérateur tranche. Rejeu fact_5fc1b42e3c38 (2026-10-22) : chaque redémarrage laissait le travail bloqué
#: `interrompu` jusqu'au retour de l'opérateur, une nuit entière perdue pour un simple redéploiement.
REPRISES_AUTO_MAX = 2
#: Un travail plus ancien que cela n'est pas repris seul : son contexte a vieilli, c'est à l'opérateur d'en juger.
REPRISE_AUTO_AGE_MAX_S = 12 * 3600


def reprendre_apres_redemarrage(ids: list[str], *, maintenant: float | None = None) -> list[str]:
    """Reprend seuls les travaux que l'arrêt du backend vient d'interrompre. Rend les identifiants relancés.

    Seul un blocage `interrompu` (propriétaire prouvé mort) est repris, jamais une approbation refusée ni une
    revue invalide. Le rôle en cours est refait depuis son début : l'orchestrateur reprend à l'état où le
    travail s'était arrêté, et les verdicts déjà rendus du cycle ne sont pas rejoués."""
    import os
    import time

    if os.environ.get("HERMES_FACTORY_REPRISE_AUTO", "1") == "0":
        return []
    store = orchestrateur().store
    maintenant = time.time() if maintenant is None else maintenant
    relances = []
    for tid in ids:
        try:
            transitions = store.transitions(tid)
            interruptions = [x for x in transitions if x["raison"] == "interrompu"]
            if not interruptions or len(interruptions) > REPRISES_AUTO_MAX:
                continue
            if maintenant - float(interruptions[-1]["le"]) > REPRISE_AUTO_AGE_MAX_S:
                continue
            orchestrateur().debloquer(tid, "reprise automatique après redémarrage du backend")
            if lancer(tid):
                relances.append(tid)
        except Exception:  # noqa: BLE001 — une reprise qui échoue laisse le travail bloqué, comme avant
            logger.warning("reprise automatique du travail %s impossible", tid, exc_info=True)
    return relances


def poser_memoire(gestionnaire: Any) -> None:
    memoire.poser(gestionnaire)


def reinitialiser() -> None:
    """Tests : oublier le singleton."""
    global _orchestrateur, _programmes
    _orchestrateur = None
    _programmes = None
    _taches.clear()
