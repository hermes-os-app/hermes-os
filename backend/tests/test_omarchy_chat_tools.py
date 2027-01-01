"""L'Assistant peut piloter Omarchy sans workspace lié (2026-09-19).

Lier un dossier au chat faisait jusqu'ici basculer tout le tour sur la
session d'agent complète (voir test_chat_par_le_harnais.py) rien que pour
atteindre les capacités natives Omarchy (theme, config, plugins, shell) —
un modèle lourd chargé sans le demander pour changer un thème. Ce fichier
vérifie que `omarchy_chat_tools` expose ces mêmes capacités (déjà
gouvernées par Aegis dans `backend/integrations/omarchy/*`) directement au
chemin direct, et que `_conversation_tools` les offre que `project_root`
soit lié ou non.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.tools.omarchy_chat_tools import execute_omarchy_tool, omarchy_tool_schemas


def _noms(schemas):
    return {s["function"]["name"] for s in schemas}


class TestLesSchemas:
    def test_couvre_les_capacites_natives(self):
        noms = _noms(omarchy_tool_schemas())
        assert noms == {
            "omarchy_health", "omarchy_theme_list", "omarchy_theme_current",
            "omarchy_theme_colors", "omarchy_theme_set",
            "omarchy_config_inventory", "omarchy_config_read",
            "omarchy_config_backups", "omarchy_config_write",
            "omarchy_config_restore", "omarchy_plugin_inventory",
            "omarchy_plugin_install", "omarchy_plugin_file_list",
            "omarchy_plugin_file_read", "omarchy_plugin_file_write",
            "omarchy_hook_list", "omarchy_hook_read", "omarchy_hook_write",
            "omarchy_shell_operation",
            # 2026-10-08 : la carte de la machine, le paquet en lecture,
            # le clonage d'un plugin intégré pour le modifier.
            "omarchy_layout", "omarchy_reference_list", "omarchy_reference_read",
            "omarchy_plugin_clone",
        }

    def test_chaque_outil_a_la_forme_ollama_openai(self):
        for schema in omarchy_tool_schemas():
            assert schema["type"] == "function"
            fonction = schema["function"]
            assert fonction["name"] and fonction["description"]
            parametres = fonction["parameters"]
            assert parametres["type"] == "object"
            assert set(parametres["required"]) <= set(parametres["properties"])


class TestConversationToolsSansWorkspace:
    """Le coeur de la demande : `_conversation_tools(None)` doit quand même
    porter les outils omarchy, contrairement aux outils de workspace."""

    def test_omarchy_present_sans_projet_lie(self):
        from backend.conversation.outils_du_tour import _conversation_tools

        noms = _noms(_conversation_tools(None))
        assert "omarchy_health" in noms
        assert "omarchy_theme_set" in noms
        assert not any(n.startswith("workspace_") for n in noms)

    def test_omarchy_reste_present_avec_un_projet_lie(self, tmp_path):
        from backend.conversation.outils_du_tour import _conversation_tools

        noms = _noms(_conversation_tools(str(tmp_path)))
        assert "omarchy_health" in noms
        assert any(n.startswith("workspace_") for n in noms)


class TestExecution:
    def test_omarchy_health_atteint_l_adaptateur_mcp(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        monkeypatch.setattr(omarchy_mcp, "omarchy_health",
                             lambda: {"cli_available": True})

        sortie = asyncio.run(execute_omarchy_tool("omarchy_health", {}))

        assert json.loads(sortie.split(":", 1)[1]) == {"cli_available": True}

    def test_theme_set_sans_nom_n_appelle_rien(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        appele = {"oui": False}
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_theme_set",
            lambda *_: appele.__setitem__("oui", True) or {})

        sortie = asyncio.run(execute_omarchy_tool("omarchy_theme_set", {}))

        assert not appele["oui"]
        assert "rien" in sortie.lower()

    def test_theme_set_transmet_le_nom(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = []
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_theme_set",
            lambda nom: recus.append(nom) or {"name": nom, "executed": True})

        asyncio.run(execute_omarchy_tool("omarchy_theme_set", {"name": "catppuccin"}))

        assert recus == ["catppuccin"]

    def test_config_write_transmet_chemin_contenu_et_project_id(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = {}

        def _faux_write(relative_path, content, *, project_id=None, task_id=None, porte=None):
            recus.update(relative_path=relative_path, content=content, project_id=project_id)
            return {"executed": True, "verified": True}

        monkeypatch.setattr(omarchy_mcp, "omarchy_config_write", _faux_write)

        asyncio.run(execute_omarchy_tool(
            "omarchy_config_write",
            {"relative_path": ".config/hypr/hyprland.lua", "content": "x = 1"},
            project_id="p-1"))

        assert recus == {"relative_path": ".config/hypr/hyprland.lua",
                          "content": "x = 1", "project_id": "p-1"}

    def test_config_write_sans_chemin_n_appelle_rien(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        appele = {"oui": False}
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_config_write",
            lambda *a, **kw: appele.__setitem__("oui", True) or {})

        sortie = asyncio.run(execute_omarchy_tool(
            "omarchy_config_write", {"content": "x"}))

        assert not appele["oui"]
        assert "rien" in sortie.lower()

    def test_shell_operation_transmet_l_operation(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = []
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_shell_operation",
            lambda operation, **kw: recus.append(operation) or {"executed": True})

        asyncio.run(execute_omarchy_tool("omarchy_shell_operation", {"operation": "ping"}))

        assert recus == ["ping"]

    def test_theme_colors_compose_le_theme_courant_et_la_palette(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp
        from backend.integrations.omarchy import theme_colors as omarchy_theme_colors

        monkeypatch.setattr(omarchy_mcp, "omarchy_theme_current",
                             lambda: {"theme": "catppuccin"})

        class _Palette:
            available = True

            def to_dict(self):
                return {"background": "#000000"}

        recus = []
        monkeypatch.setattr(
            omarchy_theme_colors, "read_theme_palette",
            lambda environment, theme: recus.append(theme) or _Palette())

        sortie = asyncio.run(execute_omarchy_tool("omarchy_theme_colors", {}))

        assert recus == ["catppuccin"]
        assert json.loads(sortie.split(":", 1)[1]) == {"background": "#000000"}

    def test_plugin_install_transmet_url_et_enable(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = {}

        def _faux_install(git_url, *, enable=False, project_id=None, task_id=None):
            recus.update(git_url=git_url, enable=enable, project_id=project_id)
            return {"executed": True, "verified": True}

        monkeypatch.setattr(omarchy_mcp, "omarchy_plugin_install", _faux_install)

        asyncio.run(execute_omarchy_tool(
            "omarchy_plugin_install",
            {"git_url": "https://example.invalid/plugin.git", "enable": "true"},
            project_id="p-1"))

        assert recus == {"git_url": "https://example.invalid/plugin.git",
                          "enable": True, "project_id": "p-1"}

    def test_plugin_install_sans_url_n_appelle_rien(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        appele = {"oui": False}
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_plugin_install",
            lambda *a, **kw: appele.__setitem__("oui", True) or {})

        sortie = asyncio.run(execute_omarchy_tool("omarchy_plugin_install", {}))

        assert not appele["oui"]
        assert "rien" in sortie.lower()

    def test_plugin_file_list_transmet_l_identifiant(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = []
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_plugin_file_list",
            lambda plugin_id: recus.append(plugin_id) or {"files": []})

        asyncio.run(execute_omarchy_tool(
            "omarchy_plugin_file_list", {"plugin_id": "exemple.notifications"}))

        assert recus == ["exemple.notifications"]

    def test_plugin_file_read_transmet_le_chemin(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = []
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_plugin_file_read",
            lambda chemin: recus.append(chemin) or {"content": "x"})

        asyncio.run(execute_omarchy_tool(
            "omarchy_plugin_file_read",
            {"relative_path": "exemple.notifications/manifest.json"}))

        assert recus == ["exemple.notifications/manifest.json"]

    def test_plugin_file_write_transmet_chemin_contenu_et_project_id(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = {}

        def _faux_write(relative_path, content, *, project_id=None, task_id=None, porte=None):
            recus.update(relative_path=relative_path, content=content, project_id=project_id)
            return {"executed": True, "verified": True}

        monkeypatch.setattr(omarchy_mcp, "omarchy_plugin_file_write", _faux_write)

        asyncio.run(execute_omarchy_tool(
            "omarchy_plugin_file_write",
            {"relative_path": "exemple.notifications/components/NotificationCard.qml",
             "content": "// x"},
            project_id="p-1"))

        assert recus == {
            "relative_path": "exemple.notifications/components/NotificationCard.qml",
            "content": "// x", "project_id": "p-1"}

    def test_plugin_file_write_sans_chemin_n_appelle_rien(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        appele = {"oui": False}
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_plugin_file_write",
            lambda *a, **kw: appele.__setitem__("oui", True) or {})

        sortie = asyncio.run(execute_omarchy_tool(
            "omarchy_plugin_file_write", {"content": "x"}))

        assert not appele["oui"]
        assert "rien" in sortie.lower()

    def test_hook_list_transmet_l_event_dir(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = []
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_hook_list",
            lambda event_dir: recus.append(event_dir) or {"files": []})

        asyncio.run(execute_omarchy_tool("omarchy_hook_list", {"event_dir": "post-boot.d"}))

        assert recus == ["post-boot.d"]

    def test_hook_list_sans_argument_liste_tout(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = []
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_hook_list",
            lambda event_dir: recus.append(event_dir) or {"files": []})

        asyncio.run(execute_omarchy_tool("omarchy_hook_list", {}))

        assert recus == [""]

    def test_hook_write_transmet_chemin_contenu_et_project_id(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        recus = {}

        def _faux_write(relative_path, content, *, project_id=None, task_id=None, porte=None):
            recus.update(relative_path=relative_path, content=content, project_id=project_id)
            return {"executed": True, "verified": True}

        monkeypatch.setattr(omarchy_mcp, "omarchy_hook_write", _faux_write)

        asyncio.run(execute_omarchy_tool(
            "omarchy_hook_write",
            {"relative_path": "post-boot.d/weather.sample", "content": "#!/bin/sh"},
            project_id="p-1"))

        assert recus == {"relative_path": "post-boot.d/weather.sample",
                          "content": "#!/bin/sh", "project_id": "p-1"}

    def test_hook_write_sans_chemin_n_appelle_rien(self, monkeypatch):
        from backend.integrations.omarchy import mcp as omarchy_mcp

        appele = {"oui": False}
        monkeypatch.setattr(
            omarchy_mcp, "omarchy_hook_write",
            lambda *a, **kw: appele.__setitem__("oui", True) or {})

        sortie = asyncio.run(execute_omarchy_tool("omarchy_hook_write", {"content": "x"}))

        assert not appele["oui"]
        assert "rien" in sortie.lower()

    def test_outil_inconnu_ne_leve_pas(self):
        sortie = asyncio.run(execute_omarchy_tool("omarchy_inexistant", {}))
        assert "Unknown tool" in sortie


class TestDispatchDepuisLaRoute:
    """`_execute_conversation_tool` doit router `omarchy_*` vers ce module,
    exactement comme `workspace_*` et `verification_*`."""

    def test_la_route_dispatche_vers_omarchy_chat_tools(self, monkeypatch):
        from backend.conversation import routes

        appele = {}

        async def _faux_execute(name, arguments, *, project_id="", annoncer=None, annule=None):
            appele["name"] = name
            appele["project_id"] = project_id
            return "ok"

        monkeypatch.setattr(routes, "_execute_conversation_tool",
                             routes._execute_conversation_tool)
        import backend.tools.omarchy_chat_tools as omarchy_chat_tools
        monkeypatch.setattr(omarchy_chat_tools, "execute_omarchy_tool", _faux_execute)

        resultat = asyncio.run(routes._execute_conversation_tool(
            "omarchy_health", {}, project_id="p-1", project_root=""))

        assert resultat == "ok"
        assert appele == {"name": "omarchy_health", "project_id": "p-1"}
