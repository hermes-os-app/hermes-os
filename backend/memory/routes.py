"""FastAPI routes for the Unified Memory (HOS-047)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Request
from pydantic import BaseModel, Field

from backend.memory.memory_manager import MemoryManager

router = APIRouter(prefix="/memory", tags=["memory"])

_manager: Optional[MemoryManager] = None


def create_memory_routes(manager: MemoryManager) -> APIRouter:
    global _manager
    _manager = manager
    return router


def _ensure():
    if _manager is None:
        from fastapi import HTTPException
        raise HTTPException(503, "Memory manager not initialized")


class RequeteRecherche(BaseModel):
    """Le contrat d'entrée de la recherche (2026-10-16). `query` absent
    donnait un `KeyError`, donc un 500 ; c'est désormais un 422."""
    query: str = Field(min_length=1)
    limit: int = Field(default=20, ge=1, le=100)
    mode: str = "hybride"
    project_id: Optional[str] = None
    genres: Optional[list[str]] = None
    vaults: Optional[list[str]] = None
    inclure_quarantaine: bool = True
    # Ancien paramètre, sans effet depuis que `MemoryManager` (mémoire
    # vive, scores constants) n'est plus une source de cette recherche.
    memory_types: Optional[list[str]] = None


def _recherche(request: Request, q: RequeteRecherche) -> dict:
    """La console de l'opérateur : `knowledge.recherche`, portée console
    (tout, ou ce projet et le global), quarantaine visible — c'est ici
    qu'on décide quoi promouvoir. Une source indisponible est **nommée**,
    jamais avalée."""
    from fastapi import HTTPException

    from backend.knowledge.recherche import ModeInconnu, rechercher

    try:
        graphe = request.app.state.container.get("memory_manager").graph
    except Exception:  # noqa: BLE001 - le graphe manque : les autres jambes répondent
        graphe = _manager.graph if _manager is not None else None
    try:
        return rechercher(q.query, mode=q.mode, projet=q.project_id, genres=q.genres,
                          vaults=q.vaults, inclure_quarantaine=q.inclure_quarantaine,
                          limite=q.limit, graphe=graphe)
    except ModeInconnu as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/search")
async def search(request: Request, payload: RequeteRecherche):
    import asyncio

    _ensure()
    return await asyncio.to_thread(_recherche, request, payload)


@router.get("/search")
async def search_get(request: Request, q: str = "", limit: int = 20, mode: str = "hybride",
                     project_id: Optional[str] = None, genres: Optional[str] = None,
                     vaults: Optional[str] = None, inclure_quarantaine: bool = True):
    """`mode` est honoré depuis le 2026-10-16 : le Cockpit l'envoyait, la
    route ne le déclarait pas, et « hybrid », « graph » et « keyword »
    rendaient la même chose."""
    import asyncio

    _ensure()
    if not q.strip():
        return {"results": [], "total": 0, "sources_indisponibles": [], "mode": mode}
    requete = RequeteRecherche(
        query=q, limit=max(1, min(limit, 100)), mode=mode, project_id=project_id or None,
        genres=[g for g in (genres or "").split(",") if g] or None,
        vaults=[v for v in (vaults or "").split(",") if v] or None,
        inclure_quarantaine=inclure_quarantaine)
    return await asyncio.to_thread(_recherche, request, requete)


async def _graphe_compact(request: Request):
    """La galaxie, relue au plus toutes les cinq secondes et envoyée seulement si elle a changé.

    Tout le calcul (relecture des sources, projection, compression) prenait 2,2 s, en partie dans la boucle du serveur ; il
    se fait à part. Une galaxie inchangée répond 304 : le navigateur garde la sienne."""
    from fastapi import Response

    from backend.api.lecture_a_part import lire_a_part
    from backend.memory import alimentation_graphe, neural_core_graph

    graph = request.app.state.container.get("memory_manager").graph

    def calculer() -> tuple[str, bytes]:
        import gzip
        import hashlib
        import json

        alimentation_graphe.actualiser(graph)
        brut = json.dumps(neural_core_graph.compact_graph_dto(graph), default=str, ensure_ascii=False,
                          separators=(",", ":")).encode()
        # mtime=0 : la même galaxie donne les mêmes octets.
        return hashlib.sha256(brut).hexdigest()[:20], gzip.compress(brut, compresslevel=5, mtime=0)

    marque, corps = await lire_a_part(f"memoire:graphe:{id(graph)}", calculer, 5.0)
    entetes = {"ETag": f'"{marque}"', "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}
    if marque in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=entetes)
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(corps, media_type="application/json", headers={**entetes, "Content-Encoding": "gzip"})
    import gzip

    return Response(gzip.decompress(corps), media_type="application/json", headers=entetes)


@router.get("/graph")
async def get_graph(request: Request, node_id: str = "", depth: int = 2,
                    max_depth: Optional[int] = None, forme: str = ""):
    """Without `node_id`: the whole graph (no cut since 2026-11-13). With it: `depth` hops
    around that node. Both shaped by `neural_core_graph` — a projection,
    never a second graph store.

    Until 2026-09-26 the global case returned `{"nodes": [], "edges": []}`
    unconditionally, and the Memory Center (which never passes a
    `node_id`) told the operator "no mission has written to the graph yet"
    whatever the graph held. A second `/memory/graph` added the same day
    in `backend/api/routes/memory.py` was shadowed by this one and never
    reached — removed rather than kept as two answers to one question.
    `max_depth` stays accepted: it was this route's parameter name, and
    the frontend has always sent `depth`, which was silently ignored.

    Reads the app's own container rather than this module's `_manager`
    global: that global is last-writer-wins across every bootstrap in a
    process, and the full test suite (several bootstraps) showed it
    answering from another app's MemoryManager."""
    from backend.memory import neural_core_graph

    if forme == "compacte" and not node_id:
        return await _graphe_compact(request)
    graph = request.app.state.container.get("memory_manager").graph
    # Routines, canal, mémoires, boucles d'outils : relus ici, parce que
    # rien ne les écrit dans le graphe quand ils changent
    # (`alimentation_graphe.actualiser`).
    import asyncio

    from backend.memory import alimentation_graphe

    await asyncio.to_thread(alimentation_graphe.actualiser, graph)
    if node_id:
        return neural_core_graph.subgraph_dto(
            graph, node_id, max_depth if max_depth is not None else depth)
    dto = neural_core_graph.global_graph_dto(graph)
    # Le graphe entier pèse plusieurs Mo (3 025 notes de coffre : 3,6 Mo de
    # JSON, mesuré le 2026-11-13) et se compresse environ six fois. Seulement
    # ici : un GZip global toucherait aussi les flux SSE.
    if "gzip" in request.headers.get("accept-encoding", ""):
        import gzip
        import json

        from fastapi import Response

        corps = gzip.compress(json.dumps(dto, default=str).encode(), compresslevel=5)
        return Response(corps, media_type="application/json",
                        headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return dto


@router.get("/experiences")
async def get_experiences(mission_type: str = "", tags: str = "", limit: int = 10):
    _ensure()
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    recommendations = _manager.recommend_for_mission(mission_type, tag_list)
    return {"recommendations": recommendations}


# POST /index n'est plus ici (2026-09-28). Il posait un vecteur sous un
# `entity_id` qu'aucun magasin ne résout — `RetrievalEngine` l'ignore
# (G-46 3/2) : indexé, jamais retrouvable. Et il masquait sous /api/v1 le
# POST /memory/index de backend/api/routes/memory.py, qui écrit dans
# l'index qu'interroge /research. C'est désormais celui-là qui répond.


@router.get("/statistics")
async def get_statistics():
    _ensure()
    from backend.api.lecture_a_part import lire_a_part

    # 400 à 840 ms mesurés dans la boucle du serveur (2026-12-23) : le chat qui s'écrit s'arrêtait d'autant.
    return await lire_a_part("memoire:statistiques", _statistiques, garder_s=15.0)


def _statistiques() -> dict:
    stats = _manager.stats()
    # 2026-09-28 : l'index que `/research` interroge (Echo) n'est pas le
    # `documents` ci-dessus (MemoryManager). En dernier, pour ne pas
    # déplacer les tuiles du Memory Center, qui montrent les cinq premiers.
    # Indisponible se dit `null`, jamais 0 : « rien d'indexé » serait faux.
    try:
        from backend.core.agent_registry import get_agent_registry

        stats["recherche"] = get_agent_registry().get("echo").documents_stats()
    except Exception:
        stats["recherche"] = None
    return stats
