"""Les outils que le chat direct offre au modèle, et leur exécution (sortis de `routes.py` le 2026-12-28)."""
from __future__ import annotations

import asyncio
import os
from typing import Any


_web_search_connector = None


def _get_web_search_connector():
    global _web_search_connector
    if _web_search_connector is None:
        from backend.tools.connectors.web_search import WebSearchConnector

        _web_search_connector = WebSearchConnector()
    return _web_search_connector


def _web_search_authorized() -> bool:
    """Aegis's ``web_search`` category (config/security.yaml), evaluated
    fresh each turn — same real, local, no-network rules check as
    ``_cloud_authorized()`` in backend/model_intelligence/routes.py. A
    live chat stream has no approval UI to pause into (unlike Missions'
    pause/resume), so below the configured autonomy threshold the tool is
    refused outright and the model is told so, rather than left hanging."""
    from backend.core.config import get_settings, load_security_config
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    settings = get_settings()
    matrix = PermissionMatrix(load_security_config())
    engine = AegisEngine(matrix, settings.allowed_paths_list)
    decision = engine.evaluate(ActionRequest(
        action_type="web_search",
        description="Real internet search requested by a chat turn",
        requesting_agent="conversation",
    ))
    return decision.verdict == Verdict.ALLOW


async def _execute_conversation_tool(
    name: str, arguments: dict[str, Any], *, project_id: str, project_root: str,
    annoncer: Any = None, annule: Any = None,
) -> str:
    """Dispatches to the right adapter by tool name — the single
    tool_executor passed to agent.respond_events, since that call takes
    exactly one. Both branches are thin adapters (web search's own
    connector; workspace/chat_tools' file_tools wrapper, shared with
    Mission execution — execution/task_executor.py) — no tool logic
    lives here."""
    if name == "web_search":
        return await _execute_web_search(name, arguments, annoncer=annoncer, annule=annule)
    if name.startswith("omarchy_"):
        from backend.tools.omarchy_chat_tools import execute_omarchy_tool
        return await execute_omarchy_tool(name, arguments, project_id=project_id,
                                          annoncer=annoncer, annule=annule)
    if name.startswith("memory_"):
        from backend.tools.memory_chat_tools import execute_memory_tool
        return await execute_memory_tool(name, arguments, project_id=project_id)
    if name.startswith("workspace_"):
        from backend.tools.workspace_chat_tools import execute_workspace_tool
        return await execute_workspace_tool(
            name, arguments, project_id=project_id, project_root=project_root,
            annoncer=annoncer, annule=annule,
        )
    if name.startswith("verification_"):
        from backend.tools.verification_chat_tools import execute_verification_tool
        return await execute_verification_tool(
            name, arguments, project_id=project_id, project_root=project_root
        )
    return f"Unknown tool {name!r} — nothing executed."


async def _execute_web_search(name: str, arguments: dict[str, Any], *,
                              annoncer: Any = None, annule: Any = None) -> str:
    if name != "web_search":
        return f"Unknown tool {name!r} — nothing executed."
    query = str(arguments.get("query", "")).strip()
    if not _web_search_authorized():
        if annoncer is None or not query:
            return (
                "Recherche refusée : validation humaine requise au niveau "
                "d'autonomie actuel (Aegis, catégorie web_search)."
            )
        # Le tour peut désormais attendre l'opérateur (2026-10-08) : la
        # recherche, nommée par sa requête, est soumise dans le Chat et
        # reprend telle quelle si elle est accordée.
        decision = await asyncio.to_thread(_recherche_accordee, query, annoncer, annule)
        if decision.verdict.value != "allow":
            return f"Recherche refusée ({decision.verdict.value}) : {decision.reason}"
    if not query:
        return "No search query was provided."
    raw_max = arguments.get("max_results")
    max_results = int(raw_max) if isinstance(raw_max, (int, float)) else None

    connector = _get_web_search_connector()
    try:
        results = await connector.search(query, max_results=max_results)
    except Exception as exc:
        return f"Search for {query!r} failed: {type(exc).__name__}: {exc}"
    if not results:
        return f"No results found for {query!r}."
    return "\n\n".join(
        f"{i}. {r.title}\n   {r.url}\n   {r.snippet}"
        for i, r in enumerate(results, start=1)
    )


def _recherche_accordee(query: str, annoncer: Any, annule: Any) -> Any:
    """Aegis sur cette recherche exacte, en attendant l'opérateur si besoin."""
    from backend.core.agent_registry import get_agent_registry
    from backend.security.aegis_engine import ActionRequest
    from backend.security.annonce_accord import AegisQuiAttend

    porte = AegisQuiAttend(get_agent_registry().get("aegis"), annoncer, annule)
    return porte.evaluate(ActionRequest(
        action_type="web_search",
        description=f"Recherche sur internet : « {query[:200]} »",
        requesting_agent="conversation",
        discriminants=(("query", query[:200]),),
    ))


#: Offered to every conversation turn — the model decides whether a given
#: question actually needs it.
#:
#: Ce commentaire nommait l'`orchestrator` comme « modèle par défaut de
#: hermes_prime ». **C'est faux** : `hermes_prime.default_task_type` vaut
#: `conversation`, dont la table `routing` place `standard` en tête —
#: ornith-9b-256k, pas gpt-oss. La justification portait donc sur un modèle
#: qui ne sert jamais ce chemin (HOS-114).
#:
#: La conclusion tient quand même, mais pour une autre raison, et mesurée :
#: ornith obtient 3/3 sur l'axe agentique du catalogue. C'est ce qui rend
#: l'offre d'outils sûre ici, pas une montée en gamme de l'orchestrateur.
#:
#: A model that never calls it
#: costs nothing extra beyond the tool schema in the prompt. Workspace
#: tools are additionally gated on project_root being non-None — no
#: active, validated workspace means no filesystem tools offered at all
#: (Workspace/Filesystem tool layer, Phase 9).
def _conversation_tools(project_root: str | None) -> list[dict[str, Any]]:
    from backend.tools.connectors.web_search import web_search_tool_schema
    from backend.tools.omarchy_chat_tools import omarchy_tool_schemas
    from backend.tools.verification_chat_tools import verification_tool_schemas
    from backend.tools.workspace_chat_tools import workspace_tool_schemas

    tools = [web_search_tool_schema()]
    # Omarchy is the machine's own desktop, not a project — offered
    # unconditionally (2026-09-19), unlike everything below this line,
    # which stays gated on project_root. Binding a folder to the Assistant
    # used to be the trigger that routed the whole turn through the real
    # Hermes Agent session (see harnais.disponible) just to reach these
    # same capabilities; that coupling is gone, and the operator's actual
    # ask was to keep desktop control reachable regardless of whether a
    # workspace happens to be linked.
    if os.name != "nt":  # sous Windows ce bureau n'existe pas, et le modèle proposait `cron` et `systemd` (2026-12-28)
        tools.extend(omarchy_tool_schemas())
    # La mémoire (2026-09-27) : offerte sans condition, comme Omarchy — un
    # souvenir permanent n'a pas besoin d'un dossier lié. Avec un projet
    # lié, la recherche se limite à sa mémoire (voir memory_chat_tools).
    from backend.tools.memory_chat_tools import memory_tool_schemas

    tools.extend(memory_tool_schemas())
    if project_root is not None:
        tools.extend(workspace_tool_schemas())
        # Les runners sont soumis à la même condition que les outils de
        # fichiers, et pour la même raison : ils s'exécutent *dans* le
        # workspace lié. Sans projet actif et validé, il n'y a pas de
        # répertoire où lancer quoi que ce soit, et l'offrir quand même
        # ferait proposer au modèle un outil qui échouerait toujours
        # (HOS-115).
        tools.extend(verification_tool_schemas())
    return tools
