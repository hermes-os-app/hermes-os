"""Invariants for the Omarchy control-plane security boundary."""
from __future__ import annotations

import json
import os
from io import StringIO

from config.hooks import acp_tool_guard
from backend.integrations.omarchy.capabilities import OMARCHY_CAPABILITIES, capability_ids
from backend.integrations.omarchy.http import router as omarchy_router
from backend.integrations.omarchy.shell import OPERATIONS


def _run_guard(payload: object, monkeypatch) -> tuple[int, str, str]:
    stdin = StringIO(json.dumps(payload))
    stdout = StringIO()
    stderr = StringIO()
    monkeypatch.setattr(acp_tool_guard.sys, "stdin", stdin)
    monkeypatch.setattr(acp_tool_guard.sys, "stdout", stdout)
    monkeypatch.setattr(acp_tool_guard.sys, "stderr", stderr)
    return acp_tool_guard.main(), stdout.getvalue(), stderr.getvalue()


def test_acp_execution_guard_blocks_terminal(monkeypatch):
    code, stdout, stderr = _run_guard({"tool_name": "terminal"}, monkeypatch)
    assert code == 0
    assert json.loads(stdout)["action"] == "block"
    assert "désactivée" in json.loads(stdout)["message"]
    assert stderr == ""


def test_acp_execution_guard_blocks_process(monkeypatch):
    code, stdout, _ = _run_guard({"tool_name": "process"}, monkeypatch)
    assert code == 0
    assert json.loads(stdout)["action"] == "block"


def test_acp_execution_guard_blocks_process_manage(monkeypatch):
    """`process_manage` is the real ACP tool_name for background-process
    control in the installed agent (`tools/process_registry.py`); `process`
    alone never matches an actual tool call."""
    code, stdout, _ = _run_guard({"tool_name": "process_manage"}, monkeypatch)
    assert code == 0
    assert json.loads(stdout)["action"] == "block"


def test_acp_execution_guard_blocks_code_execution(monkeypatch):
    code, stdout, _ = _run_guard({"tool_name": "execute_code"}, monkeypatch)
    assert code == 0
    assert json.loads(stdout)["action"] == "block"


def test_acp_execution_guard_allows_non_execution_tools(monkeypatch):
    code, stdout, stderr = _run_guard({"tool_name": "write_file"}, monkeypatch)
    assert code == 0
    assert stdout == ""
    assert stderr == ""


def test_acp_execution_guard_fails_closed_on_malformed_payload(monkeypatch):
    monkeypatch.setattr(acp_tool_guard.sys, "stdin", StringIO("not-json"))
    monkeypatch.setattr(acp_tool_guard.sys, "stdout", StringIO())
    stderr = StringIO()
    monkeypatch.setattr(acp_tool_guard.sys, "stderr", stderr)

    assert acp_tool_guard.main() == 2
    assert "malformed" in stderr.getvalue()


def test_omarchy_shell_surface_is_allowlisted():
    assert set(OPERATIONS) == {
        "ping", "rescan_plugins", "reload_config", "apply_theme",
    }
    assert all(spec.args for spec in OPERATIONS.values())


def test_omarchy_plugin_installation_is_explicitly_governed():
    """Contrat remplacé le 2026-09-19 : ce test affirmait qu'`omarchy.plugins
    .install` n'existait pas — une décision prudente tant que rien n'avait
    demandé cette capacité. L'opérateur l'a explicitement demandée pour que
    l'Assistant puisse gérer Omarchy sans passer par la session agent
    complète (voir omarchy_chat_tools.py), et a confirmé vouloir la
    capacité réelle plutôt que la seule inspection déjà en place.

    Le contrat qui remplace « ça n'existe pas » : la capacité existe,
    c'est une mutation, et elle est explicitement human-gated comme toute
    autre mutation Omarchy — jamais un accès libre au clonage git. `enable`
    et `disable` restent absents : ils n'ont jamais été demandés et
    resteraient de la surface non exercée si on les ajoutait par
    anticipation."""
    ids = set(capability_ids())
    assert "omarchy.plugins.install" in ids
    assert "omarchy.plugins.enable" not in ids
    assert "omarchy.plugins.disable" not in ids

    installation = next(c for c in OMARCHY_CAPABILITIES if c.id == "omarchy.plugins.install")
    assert installation.kind == "mutation"
    assert installation.requires_human_validation is True


# Chaque route HTTP Omarchy montée doit avoir au moins une capacité
# correspondante dans le manifeste, sinon `GET /omarchy/capabilities` ment
# par omission sur ce que le control plane sait réellement faire — c'est
# exactement le défaut trouvé et corrigé pour `/omarchy/theme/colors`
# (servie en direct par le frontend depuis omarchy-theme-bridge.tsx, mais
# absente du manifeste jusqu'ici).
_ROUTE_TO_CAPABILITY_IDS: dict[str, tuple[str, ...]] = {
    "/omarchy/health": ("omarchy.health",),
    "/omarchy/capabilities": ("omarchy.capabilities",),
    "/omarchy/config": ("omarchy.config.inspect",),
    "/omarchy/config/read": ("omarchy.config.read",),
    "/omarchy/config/backups": ("omarchy.config.backups",),
    "/omarchy/config/write": ("omarchy.config.write",),
    "/omarchy/config/restore": ("omarchy.config.restore",),
    "/omarchy/plugins": ("omarchy.plugins.inspect",),
    "/omarchy/shell": (
        "omarchy.shell.ping", "omarchy.shell.rescan_plugins",
        "omarchy.shell.reload_config", "omarchy.shell.apply_theme",
    ),
    "/omarchy/themes": ("omarchy.theme.list",),
    "/omarchy/theme/current": ("omarchy.theme.current",),
    "/omarchy/theme/colors": ("omarchy.theme.colors",),
    "/omarchy/theme/set": ("omarchy.theme.set",),
}


def test_toute_route_omarchy_montee_a_une_capacite_dans_le_manifeste():
    ids = set(capability_ids())
    routes_montees = {route.path for route in omarchy_router.routes}

    assert routes_montees == set(_ROUTE_TO_CAPABILITY_IDS), (
        "une route a été ajoutée ou retirée du routeur Omarchy sans mettre "
        "à jour cette carte route → capacité(s)")

    for route, capacites in _ROUTE_TO_CAPABILITY_IDS.items():
        manquantes = [c for c in capacites if c not in ids]
        assert not manquantes, (
            f"la route {route} n'a pas de capacité correspondante dans "
            f"OMARCHY_CAPABILITIES : {manquantes}")


def test_toute_capacite_mutation_exige_une_validation_humaine():
    """Une mutation Omarchy que le manifeste ne marque pas
    `requires_human_validation=True` échapperait à Aegis côté frontend
    (c'est le manifeste que le control plane utilise pour décider s'il doit
    demander confirmation avant d'appeler la route)."""
    for capacite in OMARCHY_CAPABILITIES:
        if capacite.kind == "mutation":
            assert capacite.requires_human_validation is True, (
                f"{capacite.id} est une mutation sans validation humaine déclarée")


def test_launcher_does_not_use_parent_environment_copy():
    source = open(
        os.path.join("backend", "ral", "adapters", "lanceur_agent.py"),
        encoding="utf-8",
    ).read()
    assert "os.environ.copy()" not in source
    assert "os.environ.update(environnement_agent)" in source
