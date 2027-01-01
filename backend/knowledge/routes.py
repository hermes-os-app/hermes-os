"""`/api/v1/knowledge/*` — état, vaults, jobs, activité, conflits, graphe.

La recherche reste `/memory/search` (même module, `knowledge.recherche`) :
un second point d'entrée pour la même question serait une seconde
réponse à maintenir.

Aucune progression n'est inventée : un job dit ses compteurs réels, lus
dans le journal, et `job_courant` est vide quand rien ne tourne.
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from backend.knowledge import instance
from backend.knowledge.service import KnowledgeService, PasseEnCours
from backend.knowledge.vaults import VaultRefuse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/knowledge", tags=["knowledge"])

_taches: set[asyncio.Task] = set()


def _svc() -> KnowledgeService:
    svc = instance.service()
    if svc is None:
        raise HTTPException(503, "service Knowledge non démarré")
    return svc


@router.get("/etat")
def etat() -> dict:
    return _svc().etat()


@router.get("/sante")
def sante() -> dict:
    """Ce qui empêcherait la chaîne de fonctionner, mesuré maintenant."""
    svc = _svc()
    hermes = svc.registre.hermes()
    compte = svc.journal.compter()
    dernier = next(iter(svc.journal.jobs(1)), None)
    controles = [
        {"id": "vault_hermes", "ok": hermes.racine.is_dir(),
         "detail": hermes.chemin if hermes.racine.is_dir()
         else f"{hermes.chemin} n'existe pas encore (créé au premier export)"},
        {"id": "conflits", "ok": compte["par_statut"].get("conflit", 0) == 0,
         "detail": f"{compte['par_statut'].get('conflit', 0)} note(s) modifiée(s) à la main"},
        {"id": "erreurs", "ok": compte["par_statut"].get("erreur", 0) == 0,
         "detail": f"{compte['par_statut'].get('erreur', 0)} note(s) en erreur"},
        {"id": "dernier_job", "ok": dernier is None or dernier["statut"] == "termine",
         "detail": "aucun job" if dernier is None
         else f"{dernier['genre']} {dernier['statut']} le {dernier['fin'] or dernier['debut']}"},
    ]
    try:
        from backend.core.agent_registry import get_agent_registry

        index = get_agent_registry().get("echo").documents_stats()
        controles.append({"id": "index", "ok": True,
                          "detail": f"{index['total_documents']} document(s), "
                                    f"{index['total_chunks']} morceau(x)"})
    except Exception as exc:  # noqa: BLE001 - dit, jamais avalé
        controles.append({"id": "index", "ok": False, "detail": f"illisible : {type(exc).__name__}"})
    from backend.knowledge.compilateur import actif

    controles.append({"id": "contexte_agent", "ok": True,
                      "detail": "injecté dans missions et conversations" if actif()
                      else "coupé (HERMES_KNOWLEDGE_CONTEXTE=0)"})
    return {"controles": controles, "familles_non_capturees": svc.etat()["familles_non_capturees"]}


class Personnel(BaseModel):
    chemin: str
    actif: bool


@router.put("/vaults/personnel")
def vault_personnel(corps: Personnel) -> dict:
    """Activer ou désactiver un vault de l'opérateur — en lecture seule
    dans tous les cas."""
    try:
        return _svc().registre.definir_personnel(corps.chemin, corps.actif).vers_dict()
    except VaultRefuse as exc:
        raise HTTPException(422, str(exc)) from exc


class Job(BaseModel):
    genre: Literal["export", "backfill", "ingestion"]
    simulation: bool = False
    familles: Optional[list[str]] = None
    vaults: Optional[list[str]] = None


@router.post("/jobs", status_code=202)
async def lancer(corps: Job) -> dict:
    """Lancé en fond ; l'état se suit sur `/knowledge/etat`. La simulation
    d'un backfill ou d'un export ne touche ni au vault, ni aux curseurs."""
    svc = _svc()
    if svc.occupe():
        raise HTTPException(409, "une passe tourne déjà")
    if corps.genre == "ingestion":
        travail = lambda: svc.ingerer(corps.vaults)  # noqa: E731
    else:
        travail = lambda: svc.passe(  # noqa: E731
            genre=corps.genre, simulation=corps.simulation, familles=corps.familles,
            depuis_zero=corps.genre == "backfill")

    async def fond():
        try:
            await asyncio.to_thread(travail)
        except PasseEnCours:
            logger.info("knowledge : passe déjà en cours")
        except Exception:  # pragma: no cover - le job a son propre bilan
            logger.exception("job knowledge en échec")

    tache = asyncio.get_running_loop().create_task(fond(), name=f"knowledge-{corps.genre}")
    _taches.add(tache)
    tache.add_done_callback(_taches.discard)
    await asyncio.sleep(0.05)
    return {"lance": True, "genre": corps.genre, "simulation": corps.simulation,
            "job_courant": svc.job_courant}


@router.post("/jobs/annuler")
def annuler() -> dict:
    return {"annule": _svc().annuler()}


@router.get("/jobs/{job_id}")
def job(job_id: str) -> dict:
    j = _svc().journal.job(job_id)
    if j is None:
        raise HTTPException(404, job_id)
    return j


@router.get("/activite")
def activite(limite: int = 50, decalage: int = 0, famille: Optional[str] = None,
             projet: Optional[str] = None) -> dict:
    svc = _svc()
    notes = svc.journal.notes(limite=max(1, min(limite, 500)), decalage=max(0, decalage),
                              familles=(famille,) if famille else None, projet=projet)
    vault = svc.registre.hermes()
    return {"notes": notes, "vault": {"nom": vault.nom, "chemin": vault.chemin}}


@router.get("/conflits")
def conflits() -> dict:
    j = _svc().journal
    return {"notes": [n for statut in ("conflit", "erreur", "ignoree")
                      for n in j.notes(statut=statut, limite=500)]}


class Resolution(BaseModel):
    choix: Literal["garder", "prendre", "reactiver"]


@router.post("/conflits/{hos_id:path}")
def resoudre(hos_id: str, corps: Resolution) -> dict:
    try:
        return _svc().resoudre_conflit(hos_id, corps.choix)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/notes/{hos_id:path}")
def note(hos_id: str) -> dict:
    """Une note du vault Hermes OS, lue telle qu'elle est sur le disque
    (modifiée à la main comprise), avec sa ligne de journal."""
    from backend.knowledge.ecriture import EcritureRefusee, lire_octets

    svc = _svc()
    ligne = svc.journal.note(hos_id)
    if ligne is None:
        raise HTTPException(404, hos_id)
    try:
        octets = lire_octets(svc.registre.hermes(), ligne["chemin"])
    except EcritureRefusee as exc:
        raise HTTPException(403, str(exc)) from exc
    return {**ligne, "present": octets is not None,
            "contenu": (octets or b"").decode("utf-8", errors="replace")[:50_000]}


# -- graphe : chemin et provenance ------------------------------------------
def _graphe(request: Request):
    svc = instance.service()
    if svc is not None and svc.graphe is not None:
        return svc.graphe
    return request.app.state.container.get("memory_manager").graph


@router.get("/graphe/chemin")
def chemin(request: Request, de: str, a: str, max_sauts: int = 6) -> dict:
    """Le plus court chemin entre deux entités, liens pris dans les deux
    sens (une provenance se lit aussi bien de la note vers la mission que
    l'inverse). Vide si aucun chemin sous `max_sauts`."""
    g = _graphe(request)
    if g.get_node(de) is None or g.get_node(a) is None:
        raise HTTPException(404, "entité inconnue")
    voisins: dict[str, list[tuple[str, str]]] = {}
    for e in g.get_all_edges():
        voisins.setdefault(e.source_id, []).append((e.target_id, e.relation))
        voisins.setdefault(e.target_id, []).append((e.source_id, e.relation))
    precedent: dict[str, tuple[str, str] | None] = {de: None}
    file = deque([(de, 0)])
    while file:
        n, d = file.popleft()
        if n == a or d >= max(1, min(max_sauts, 10)):
            continue
        for v, rel in voisins.get(n, []):
            if v not in precedent:
                precedent[v] = (n, rel)
                file.append((v, d + 1))
    if a not in precedent:
        return {"trouve": False, "noeuds": [], "aretes": []}
    noeuds, aretes, n = [a], [], a
    while precedent[n] is not None:
        p, rel = precedent[n]
        aretes.append({"de": p, "a": n, "relation": rel})
        noeuds.append(p)
        n = p
    noeuds.reverse()
    aretes.reverse()
    return {"trouve": True, "aretes": aretes,
            "noeuds": [{"id": x, "label": g.get_node(x).label, "type": g.get_node(x).node_type}
                       for x in noeuds]}


@router.get("/graphe/provenance/{node_id:path}")
def provenance(request: Request, node_id: str) -> dict:
    """D'où vient une entité : ses propriétés, la note qui la projette
    dans le vault Hermes OS, et les notes Obsidian qui la citent."""
    g = _graphe(request)
    n = g.get_node(node_id)
    if n is None:
        raise HTTPException(404, node_id)
    props = {k: v for k, v in (n.properties or {}).items()
             if isinstance(v, (str, int, float, bool)) and len(str(v)) < 500}
    svc = instance.service()
    note = None
    if svc is not None:
        hos_id = props.get("hos_id") or node_id.replace("conversation:", "conv:", 1).replace(
            "project:", "projet:", 1)
        note = svc.journal.note(str(hos_id))
    citee_par = [{"id": e.source_id, "label": g.get_node(e.source_id).label}
                 for e in g.get_all_edges()
                 if e.target_id == node_id and e.relation in ("projette", "links_to")
                 and g.get_node(e.source_id) is not None][:50]
    return {"id": node_id, "type": n.node_type, "label": n.label, "proprietes": props,
            "note": note, "cite_par": citee_par}
