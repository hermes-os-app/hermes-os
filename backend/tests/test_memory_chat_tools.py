"""La mémoire offerte à l'Assistant (2026-09-27).

L'incident : le chat n'avait aucun accès à la mémoire — un fait retenu, un
document indexé n'atteignaient jamais une conversation, alors que Hermes
Agent y accédait par MCP. Ces tests fixent que les outils existent sans
condition, passent par la surface MCP (donc par la règle de quarantaine
HOS-249), respectent la portée du projet lié, et disent la quarantaine.
"""
from __future__ import annotations

import asyncio

from backend.conversation.outils_du_tour import _conversation_tools, _execute_conversation_tool


def _noms(project_root):
    return {t["function"]["name"] for t in _conversation_tools(project_root)}


def test_memory_tools_are_offered_without_a_linked_project():
    assert {"memory_search", "memory_remember"} <= _noms(None)


def test_search_goes_through_the_mcp_surface_with_the_project_scope(monkeypatch):
    from backend.mcp_server import server as mcp

    appels = []

    def _search(query, n_results=5, project_id=None):
        appels.append((query, n_results, project_id))
        return [{"content": "l'opérateur préfère le thème Osaka Jade", "source": "memory"}]

    monkeypatch.setattr(mcp, "memory_search", _search)
    sortie = asyncio.run(_execute_conversation_tool(
        "memory_search", {"query": "thème préféré"}, project_id="p-1", project_root=""))
    assert appels == [("thème préféré", 5, "p-1")]
    assert "Osaka Jade" in sortie


def test_no_project_means_permanent_memory_not_every_project(monkeypatch):
    from backend.mcp_server import server as mcp

    appels = []
    monkeypatch.setattr(mcp, "memory_search",
                        lambda q, n=5, p=None: appels.append(p) or [])
    asyncio.run(_execute_conversation_tool(
        "memory_search", {"query": "x"}, project_id="", project_root=""))
    assert appels == [None]


def test_remember_says_the_entry_is_quarantined(monkeypatch):
    """HOS-249 : ce qu'un modèle écrit part en quarantaine. Le modèle doit
    le savoir, sinon il annonce à l'opérateur un souvenir qu'il ne
    relira pas."""
    from backend.mcp_server import server as mcp

    monkeypatch.setattr(mcp, "memory_remember",
                        lambda type_, content, tags=None, confidence=1.0, project_id=None:
                        {"id": "m-1", "type": type_, "content": content})
    sortie = asyncio.run(_execute_conversation_tool(
        "memory_remember", {"type": "preference", "content": "thème Osaka Jade"},
        project_id="", project_root=""))
    assert "QUARANTAINE" in sortie


def test_remember_really_quarantines_through_the_real_store(tmp_path, monkeypatch):
    """Pas seulement le texte : l'entrée écrite par l'outil n'est pas
    relue par la recherche côté agent tant qu'un humain ne l'a pas
    promue."""
    from backend.core.agent_registry import get_agent_registry
    from backend.core.config import get_settings
    from backend.mcp_server import server as mcp

    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "memory.db"))
    get_settings.cache_clear()
    get_agent_registry.cache_clear()
    echo = get_agent_registry().get("echo")
    monkeypatch.setattr(mcp, "_echo", lambda: echo)
    asyncio.run(_execute_conversation_tool(
        "memory_remember", {"type": "preference", "content": "zygomorphe préféré"},
        project_id="", project_root=""))
    try:
        assert echo.search_memories_pour_agent("zygomorphe") == []
        # Et elle existe bien : l'humain la voit, pour pouvoir la promouvoir.
        assert any("zygomorphe" in m.content for m in echo.list_memories())
    finally:
        get_settings.cache_clear()
        get_agent_registry.cache_clear()
