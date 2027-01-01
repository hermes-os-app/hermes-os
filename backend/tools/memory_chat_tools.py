"""La mémoire de Hermes, offerte à l'Assistant comme outils (2026-09-27).

Le chat n'avait aucun accès à la mémoire : un fait retenu la veille, un
document indexé, une décision de projet — rien de tout cela n'atteignait
une conversation. Hermes Agent y accède depuis longtemps par MCP
(`memory_search`, `memory_remember`) ; l'Assistant, non.

## Pourquoi des outils, et pas une classification

Le plan Laya a écarté l'autre voie : classer chaque message pour décider
quand injecter de la mémoire, c'est choisir à la place du modèle ce qu'il
doit savoir. Ici, c'est le modèle qui décide d'interroger sa mémoire,
comme il décide d'une recherche web.

## Ce que ce module ne fait pas

Aucune logique : chaque fonction est un adaptateur mince sur
`backend/mcp_server/server.py`, la surface même qu'emprunte Hermes Agent.
La règle de confiance vit là-bas et s'applique à l'identique (HOS-249) :
un souvenir écrit par un modèle part en **quarantaine** et n'en sort que
par une promotion humaine (Knowledge › Mémoire). Le résultat de l'outil le
dit, pour que le modèle ne promette pas à l'opérateur un souvenir qu'il ne
pourra pas relire.
"""
from __future__ import annotations

import json
from typing import Any

from backend.tools.omarchy_chat_tools import _outil


def memory_tool_schemas() -> list[dict[str, Any]]:
    return [
        _outil(
            "memory_search",
            "Search what Hermes remembers: facts and preferences stored "
            "earlier, and documents indexed into its memory. Use it when the "
            "operator refers to something from a past conversation, a past "
            "decision, or their own preferences. Scoped to the linked project "
            "when there is one, otherwise to permanent memory.",
            {"query": "What to look for, in natural language.",
             "n_results": "How many results (default 5)."},
            requis=["query"],
        ),
        _outil(
            "memory_remember",
            "Store one durable fact the operator explicitly asks you to "
            "remember (a preference, a decision, a rule). Anything written "
            "this way is quarantined until the operator approves it in "
            "Knowledge › Mémoire — tell them so, and do not claim it is "
            "already remembered.",
            {"type": "Kind of memory: preference, decision, rule, architecture, "
                     "roadmap or documentation.",
             "content": "The fact itself, in one or two sentences."},
        ),
    ]


def _rendre(titre: str, contenu: Any) -> str:
    return f"{titre} :\n{json.dumps(contenu, ensure_ascii=False, indent=2, default=str)}"


async def execute_memory_tool(
    name: str, arguments: dict[str, Any], *, project_id: str = "",
) -> str:
    import asyncio

    from backend.mcp_server import server as mcp

    projet = project_id or None
    if name == "memory_search":
        requete = str(arguments.get("query", "")).strip()
        if not requete:
            return "Aucune requête fournie — rien n'a été cherché."
        try:
            n = max(1, min(int(arguments.get("n_results") or 5), 20))
        except (TypeError, ValueError):
            n = 5
        try:
            resultats = await asyncio.to_thread(mcp.memory_search, requete, n, projet)
        except Exception as exc:
            return f"Recherche mémoire en échec : {type(exc).__name__}: {exc}"
        if not resultats:
            return f"Rien en mémoire pour {requete!r}."
        return _rendre(f"Mémoire pour {requete!r}", resultats)

    if name == "memory_remember":
        contenu = str(arguments.get("content", "")).strip()
        type_ = str(arguments.get("type", "")).strip() or "preference"
        if not contenu:
            return "Aucun contenu fourni — rien n'a été retenu."
        try:
            entree = await asyncio.to_thread(mcp.memory_remember, type_, contenu, None, 1.0, projet)
        except Exception as exc:
            return f"Écriture mémoire en échec : {type(exc).__name__}: {exc}"
        return _rendre(
            "Retenu, EN QUARANTAINE jusqu'à validation par l'opérateur dans "
            "Knowledge › Mémoire — ne pas le présenter comme déjà mémorisé", entree)

    return f"Unknown tool {name!r} — nothing executed."
