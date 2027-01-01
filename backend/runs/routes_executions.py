"""`/executions` — la vue d'exécution : missions, et objectifs archivés.

Cette surface **ne contient aucune logique d'exécution** : chaque action
est rendue à la primitive qui la possède déjà — `mission/routes.py` pour
une mission, `AegisAgent` pour un accord. Les objectifs de l'ancien moteur
autonome (retiré) restent lisibles et se retirent de la liste, mais ne se
démarrent, ne se pausent ni ne s'annulent plus : confier un but, c'est
ouvrir un travail de la Factory. Elle existe pour que la vue d'exécution
n'ait qu'une adresse par exécution et qu'une forme de réponse
(`runs/projection.py`).

Le Projet de travail est le `Project` canonique (`backend/projects/`).
La vue envoie son identifiant ; c'est **ici** qu'il devient le dossier,
le dépôt et la branche que les portes Aegis et l'outil de fichier
consomment — une seule liaison, construite au même endroit, au lieu de
quatre champs saisis séparément qui pouvaient se contredire (un
`project_id` validé à côté d'un `local_path` pointant ailleurs).
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.runs.pieces_jointes import ImageJointe, PieceRefusee

logger = logging.getLogger("hermes_os.runs.routes_executions")

router = APIRouter(prefix="/executions", tags=["executions"])


class NouvelleExecution(BaseModel):
    mode: str  # "mission" ; "objectif" n'est plus accepté (moteur retiré)
    texte: str
    titre: str = ""
    projet_id: str = ""
    modele_id: str = ""
    #: Budget de temps de la mission, en secondes. 0 : le défaut (HOS-247).
    budget_s: float = 0.0
    #: Lancer dès la création. Une mission se crée d'abord pour qu'on voie
    #: son plan (l'aperçu).
    demarrer: bool = False
    #: Déposées dans le workspace et décrites par Hermes Eyes avant le
    #: départ (`runs/pieces_jointes.py`). Exigent un projet.
    images: list[ImageJointe] = []
    #: Routage de cette exécution : `{"strategie": ..., "modele": ...}`,
    #: vide = la politique de l'opérateur (`ral/routage_hybride.py`).
    routage: dict[str, str] = {}


class Decision(BaseModel):
    approuve: bool


def _projet_valide(projet_id: str) -> Any:
    """Le Project, s'il est actif **et** validé. Sinon 422, dit.

    Un projet non validé ne donnerait à la mission aucun outil de fichier
    (`_workspace_project_for`) : l'accepter produirait exactement la mission
    « réussie » au-dessus d'un dossier intact que ce dépôt a déjà payée.
    """
    if not projet_id:
        return None
    from backend.projects.store import get_project_store

    projet = get_project_store().get(projet_id)
    if projet is None:
        raise HTTPException(422, f"projet {projet_id!r} inconnu")
    if str(projet.status) != "active" or str(projet.validation_status or "") != "valid":
        raise HTTPException(422, (
            f"le projet {projet.name!r} n'est pas actif et validé "
            f"(statut {projet.status}, validation {projet.validation_status or 'jamais faite'})"))
    return projet


def _projection(cle: str) -> dict:
    from backend.runs.projection import projeter

    projection = projeter(cle)
    if projection is None:
        raise HTTPException(404, f"exécution {cle!r} inconnue")
    return projection


@router.get("")
async def lister(limite: int = Query(100, ge=1, le=500)) -> dict:
    from backend.runs.projection import lister as _lister

    executions = _lister(limite)
    return {"executions": executions, "total": len(executions)}


@router.get("/politique")
async def politique() -> dict:
    """Ce qui gouverne réellement une exécution lancée maintenant.

    Lu, jamais réglé d'ici : ces réglages appartiennent à l'opérateur
    (variables d'environnement, niveau d'autonomie). Une vue qui
    proposerait « rapide / qualité » sans qu'aucun chemin du backend ne le
    lise ferait croire à un choix qui n'existe pas.
    """
    import os

    from backend.execution.execution_models import BUDGET_MISSION_PAR_DEFAUT_S
    from backend.execution.task_executor import _harnais_par_defaut, budget_du_tour
    from backend.ral import cloud_par_agent

    # §9.4 : le cloud passe par Hermes Agent ; ouvert = clé posée, non
    # refusée, et pas un payant sans plafond.
    from backend.security import cles_api

    identifiants = [
        *cles_api.SERVICES.keys(),
        cloud_par_agent.CLAUDE_SUBSCRIPTION_ID,
    ]
    cloud_disponible = any(
        cloud_par_agent.ouverture(identifiant)[0]
        for identifiant in identifiants
    )
    niveau = None
    try:
        from backend.api.routes.security import _matrice

        niveau = _matrice().autonomy_level
    except Exception:  # noqa: BLE001
        niveau = None
    impose = os.environ.get("HERMES_MISSION_MODEL", "").strip()
    from backend.ral import routage_hybride

    pol = routage_hybride.politique()
    return {
        "strategie_routage": pol.strategie,
        "repli_local": pol.repli_local,
        "routage": "impose" if impose else "auto",
        "modele_impose": impose,
        "cloud_disponible": cloud_disponible,
        "local_strict": not cloud_disponible,
        "harnais_agent": _harnais_par_defaut(),
        "budget_tour_agent_s": budget_du_tour(),
        "budget_mission_defaut_s": BUDGET_MISSION_PAR_DEFAUT_S,
        "niveau_autonomie": niveau,
        "parallelisme": "décidé par ResourceManager (places VRAM réelles)",
    }


@router.get("/routage")
async def routage_lire() -> dict:
    """La politique de routage local/cloud en vigueur, ses défauts livrés,
    et ce que le cloud peut servir maintenant (pour le sélecteur)."""
    import asyncio

    from backend.ral import cloud_par_agent, routage_hybride

    modeles: list[dict] = []
    try:
        services = await asyncio.to_thread(cloud_par_agent.catalogue)
    except Exception as exc:  # noqa: BLE001 — état explicite pour l'interface
        ouvert = False
        raison = f"Catalogue cloud illisible : {type(exc).__name__}"
    else:
        # Un modèle n'est proposé que si son fournisseur est effectivement ouvert.
        modeles = [
            modele
            for service in services
            if service.get("ouvert")
            for modele in service.get("modeles", [])
        ]
        ouvert = bool(modeles)
        if ouvert:
            raison = ""
        else:
            raisons = [
                f"{service.get('nom') or service.get('service', 'Cloud')}: "
                f"{service['raison']}"
                for service in services
                if service.get("raison")
            ]
            raison = " ; ".join(raisons) or "Aucun modèle cloud disponible."

    return {"politique": routage_hybride.politique().en_dict(),
            "defauts": routage_hybride.defauts().en_dict(),
            "strategies": list(routage_hybride.STRATEGIES),
            "types_tache": list(routage_hybride.TYPES_TACHE),
            "cloud": {"ouvert": ouvert, "raison": raison, "modeles": modeles}}


@router.put("/routage")
async def routage_regler(corps: dict) -> dict:
    """Régler la politique (écriture atomique dans la racine d'état).

    Elle ne peut ouvrir aucun fournisseur : clé, plafond de dépense et
    accord Aegis par envoi restent les portes du cloud."""
    from backend.ral import routage_hybride

    try:
        pol = routage_hybride.enregistrer(corps)
    except routage_hybride.PolitiqueInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"politique": pol.en_dict()}


@router.delete("/routage")
async def routage_reinitialiser() -> dict:
    from backend.ral import routage_hybride

    return {"politique": routage_hybride.reinitialiser().en_dict()}


class DemandeAPreparer(BaseModel):
    mode: str
    texte: str
    projet_id: str = ""


@router.post("/preparer")
async def preparer(demande: DemandeAPreparer) -> dict:
    """La demande rangée dans le gabarit du mode (`runs/preparation_demande`).

    Une **proposition** : rien n'est lancé, rien n'est réécrit d'office.
    L'interface la montre ; l'opérateur l'applique avant de lancer, et le
    texte appliqué part par `POST /executions` comme une demande tapée."""
    from backend.runs.preparation_demande import DemandeInvalide
    from backend.runs.preparation_demande import preparer as _preparer

    projet = _projet_valide(demande.projet_id) if demande.projet_id else None
    try:
        p = _preparer(demande.mode, demande.texte,
                      projet={"nom": projet.name, "chemin": projet.root_path or ""} if projet else None)
    except DemandeInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    return p.en_dict()


@router.post("")
async def creer(demande: NouvelleExecution) -> dict:
    texte = demande.texte.strip()
    if not texte:
        raise HTTPException(422, "la demande est vide")
    projet = _projet_valide(demande.projet_id)
    if demande.mode == "objectif":
        raise HTTPException(422, "le mode autonome est retiré : confie ce but à la Factory "
                                 "(POST /factory/travaux)")
    if demande.mode != "mission":
        raise HTTPException(422, "mode inconnu : 'mission'")
    from backend.ral import routage_hybride

    try:
        pref = routage_hybride.preference(demande.routage)
    except routage_hybride.PolitiqueInvalide as exc:
        raise HTTPException(422, f"routage : {exc}") from exc
    routage = {} if pref.vide else {"strategie": pref.strategie, "modele": pref.modele}

    images: list[dict] = []
    if demande.images:
        # Sans workspace, une image n'aurait nulle part où être lue par
        # l'agent : la description seule ferait croire qu'il l'a.
        if projet is None or not projet.root_path:
            raise HTTPException(422, "des images jointes exigent un projet de travail")
        from backend.runs.pieces_jointes import joindre

        try:
            texte, deposees = await joindre(demande.images, projet.root_path, texte)
        except PieceRefusee as exc:
            raise HTTPException(422, str(exc)) from exc
        images = [d.to_dict() for d in deposees]

    from backend.mission import routes as mission_routes

    corps: dict[str, Any] = {
        "title": (demande.titre or texte.splitlines()[0])[:120],
        "description": texte,
        "template_id": demande.modele_id or None,
    }
    if routage:
        corps["metadata"] = {"routage": routage}
    if projet is not None:
        corps.update({"project_id": projet.id, "local_path": projet.root_path or "",
                      "repository": projet.repository or "", "branch": projet.branch or ""})
    cree = await mission_routes.create_mission(corps)
    mission_id = cree.get("mission_id")
    if not mission_id:
        raise HTTPException(500, "mission non créée")
    if demande.budget_s and demande.budget_s > 0:
        mission = mission_routes.get_mission_by_id(mission_id)
        if mission is not None:
            mission.max_duration_seconds = float(demande.budget_s)
            mission_routes.persist_mission(mission)
    if not cree.get("nodes"):
        projection = _projection(mission_id)
        projection["avertissement"] = ("la décomposition n'a produit aucune tâche — "
                                       "rien ne peut être lancé")
        return _avec_images(projection, images)
    if demande.demarrer:
        await mission_routes.start_mission(mission_id, detache=True)
    return _avec_images(_projection(mission_id), images)


def _avec_images(projection: dict, images: list[dict]) -> dict:
    if images:
        projection["images"] = images
    return projection


@router.get("/jetons-estimes")
async def jetons_estimes(limite: int = Query(5000, ge=1, le=20000)) -> dict:
    """L'estimation de jetons (4 caractères/jeton) face aux compteurs de
    llama-server, par modèle. Lecture seule, avant `/{cle}` qui la masquerait.
    """
    from backend.runs import jetons_estimes as _je
    from backend.runs.journal_execution import journal as _journal

    return _je.depuis_le_journal(_journal().lire_type("execution.routage", limite=limite))


@router.get("/{cle}")
async def lire(cle: str) -> dict:
    return _projection(cle)


@router.get("/{cle}/journal")
async def journal(cle: str, apres: int = Query(0, ge=0), limite: int = Query(1000, ge=1, le=5000)) -> dict:
    """Le fil, à partir d'un numéro d'ordre. C'est ce que la vue relit en
    se reconnectant : tout ce qu'elle a manqué, sans trou ni doublon."""
    from backend.runs.journal_execution import journal as _journal
    from backend.runs.projection import projeter

    projection = projeter(cle)
    canonique = projection["id"] if projection else cle
    entrees = _journal().lire(canonique, apres=apres, limite=limite)
    return {"execution": canonique, "entrees": entrees,
            "dernier_seq": _journal().dernier_seq(canonique)}


async def _mission_ou_objectif(cle: str) -> tuple[str, str]:
    projection = _projection(cle)
    return projection["mode"], projection["id"]


@router.post("/{cle}/demarrer")
async def demarrer(cle: str) -> dict:
    mode, canonique = await _mission_ou_objectif(cle)
    if mode != "mission":
        raise HTTPException(409, "un objectif démarre à sa création")
    from backend.mission import routes as mission_routes

    reponse = await mission_routes.start_mission(canonique, detache=True)
    projection = _projection(canonique)
    if reponse.get("error"):
        projection["refus"] = reponse["error"]
    return projection


def _refuser_un_objectif_archive(mode: str) -> None:
    if mode == "objectif":
        raise HTTPException(409, "objectif de l'ancien moteur autonome : en lecture seule, "
                                 "il se supprime de la liste mais ne se reprend plus")


@router.post("/{cle}/pause")
async def pause(cle: str) -> dict:
    mode, canonique = await _mission_ou_objectif(cle)
    _refuser_un_objectif_archive(mode)
    from backend.mission import routes as mission_routes

    reponse = await mission_routes.pause_mission(canonique)
    projection = _projection(canonique)
    if reponse.get("error"):
        projection["refus"] = reponse["error"]
    return projection


@router.post("/{cle}/reprendre")
async def reprendre(cle: str) -> dict:
    mode, canonique = await _mission_ou_objectif(cle)
    _refuser_un_objectif_archive(mode)
    from backend.mission import routes as mission_routes

    reponse = await mission_routes.resume_mission(canonique, detache=True)
    projection = _projection(canonique)
    if reponse.get("error"):
        projection["refus"] = reponse["error"]
    return projection


@router.post("/{cle}/annuler")
async def annuler(cle: str) -> dict:
    mode, canonique = await _mission_ou_objectif(cle)
    _refuser_un_objectif_archive(mode)
    from backend.mission import routes as mission_routes

    reponse = await mission_routes.cancel_mission(canonique)
    annulee = not reponse.get("error") and reponse.get("status") == "cancelled"
    projection = _projection(canonique)
    if not annulee:
        # Smoke test 2026-10-07 : une annulation arrivée après la fin
        # répondait 200 sans un mot — on lisait « terminée » comme un
        # refus d'annuler. Même champ que `reprendre`, lu par la vue.
        projection["refus"] = (f"rien à annuler : l'exécution est déjà "
                               f"{projection.get('phase') or 'finie'}")
    return projection


#: Les statuts qu'aucune suite n'attend plus. Une exécution qui n'en a pas
#: mais que plus rien ne fait avancer (bloquée, interrompue, en pause) est
#: annulée avant d'être retirée : sa suppression ne laisse rien d'à moitié
#: vivant derrière elle.
STATUTS_TERMINES = frozenset({"completed", "failed", "cancelled"})


def _supprimer(projection: dict) -> None:
    """Retire une exécution de la liste et de son journal (décision de
    l'opérateur, 2026-10-07 : terminées comme bloquées).

    Ni le workspace, ni les runs, ni l'audit : ils sont la trace de ce qui a
    eu lieu (T-21), la liste n'est que la vue de l'opérateur. Sans cette
    suppression, elle ne faisait que s'allonger — dix objectifs annulés en
    une journée d'essais le 2026-10-07.

    Seule une exécution **vivante** — un pilote la fait avancer en ce
    moment — est refusée : la supprimer laisserait un agent travailler
    pour une ligne qui n'existe plus."""
    from backend.mission import pilote
    from backend.mission import routes as mission_routes
    from backend.runs.journal_execution import journal

    cle, mode = projection["id"], projection["mode"]
    if pilote.est_vivant(cle) or projection.get("vivant"):
        raise HTTPException(409, (
            f"exécution {projection.get('phase') or projection.get('statut')} et "
            "encore active : annule-la d'abord, elle se supprime ensuite"))
    mission_id = projection.get("mission_id") or (cle if mode == "mission" else "")
    if mode == "objectif":
        from backend.runs.archives_objectifs import archive

        archive().supprimer(cle)
    elif str(projection.get("statut")) not in STATUTS_TERMINES:
        mission = mission_routes.get_mission_by_id(mission_id)
        if mission is not None:
            try:
                from backend.mission.mission_models import MissionStatus

                mission.status = MissionStatus.CANCELLED
            except Exception:  # noqa: BLE001 - la suppression suit de toute façon
                pass
    if mission_id:
        try:
            del mission_routes._missions[mission_id]  # noqa: SLF001
        except KeyError:
            pass
        journal().supprimer(mission_id)
    journal().supprimer(cle)


@router.delete("/{cle}")
async def supprimer(cle: str) -> dict:
    projection = _projection(cle)
    _supprimer(projection)
    return {"supprimee": projection["id"], "mode": projection["mode"]}


@router.post("/purger")
async def purger(mode: Optional[str] = None) -> dict:
    """Supprime toutes les exécutions que plus rien ne fait avancer —
    terminées, échouées, annulées, bloquées. Les vivantes restent.

    `mode` (`mission` ou `objectif`) borne la purge au filtre affiché : un
    bouton « Nettoyer » sous l'onglet Missions qui effaçait aussi les
    objectifs supprimait ce que l'opérateur n'avait pas sous les yeux."""
    from backend.runs.projection import lister as _lister

    if mode not in (None, "mission", "objectif"):
        raise HTTPException(422, "mode : `mission` ou `objectif`")
    supprimees: list[str] = []
    for ligne in _lister(500):
        if not ligne.get("vivant") and (mode is None or ligne.get("mode") == mode):
            try:
                _supprimer(_projection(ligne["id"]))
            except HTTPException:
                continue
            supprimees.append(ligne["id"])
    return {"supprimees": supprimees, "total": len(supprimees)}


@router.post("/{cle}/approbations/{approbation_id}")
async def decider(cle: str, approbation_id: str, decision: Decision) -> dict:
    """Approuver ou refuser **depuis le fil d'exécution**.

    Le même chemin que `POST /security/approvals/{id}` : `AegisAgent`
    enregistre la décision (usage unique, durée limitée), puis
    `apres_decision` lui donne sa suite. Aucune seconde politique ici.
    """
    from backend.core.agent_registry import get_agent_registry
    from backend.runs.suite_des_accords import apres_decision

    projection = _projection(cle)
    connues = {a["id"] for a in projection.get("approbations") or []}
    if approbation_id not in connues:
        raise HTTPException(404, "cette demande n'appartient pas à cette exécution")
    resultat = get_agent_registry().get("aegis").decide_approval(
        approbation_id, approved=decision.approuve)
    if resultat is None:
        raise HTTPException(404, f"demande {approbation_id!r} inconnue")
    suite = apres_decision(resultat)
    projection = _projection(cle)
    projection["suite"] = suite
    return projection


@router.get("/{cle}/diff")
async def diff(cle: str, chemin: str = Query(..., min_length=1)) -> dict:
    from backend.runs.projection import diff_fichier

    resultat = diff_fichier(cle, chemin)
    if resultat is None:
        raise HTTPException(404, f"exécution {cle!r} inconnue")
    return resultat


def _workspace_de(cle: str) -> str:
    racine = str(((_projection(cle).get("projet") or {}).get("racine")) or "")
    if not racine:
        raise HTTPException(409, "cette exécution n'a pas de workspace à publier")
    return racine


@router.get("/{cle}/publication")
async def publication(cle: str) -> dict:
    from backend.runs import publication as _pub

    return _pub.etat(cle)


@router.post("/{cle}/publication")
async def publier(cle: str) -> dict:
    """Une copie filtrée du site, derrière un tunnel Cloudflare éphémère.
    Voir `backend/runs/publication.py` pour ce qui est publié."""
    from backend.runs import publication as _pub

    try:
        return await _pub.publier(cle, _workspace_de(cle))
    except _pub.PublicationImpossible as erreur:
        raise HTTPException(409, str(erreur)) from erreur


@router.delete("/{cle}/publication")
async def depublier(cle: str) -> dict:
    from backend.runs import publication as _pub

    return await _pub.arreter(cle)


def creer_routeur() -> APIRouter:
    return router


__all__ = ["router"]
