from backend.integrations.omarchy import mcp
from backend.integrations.omarchy.command_executor import OmarchyCommandResult
from backend.integrations.omarchy.theme import OmarchyThemeResult


def test_theme_list_adapter_returns_json_safe_values(monkeypatch) -> None:
    class FakeOperations:
        def list_themes(self):
            return OmarchyCommandResult(
                command=("omarchy", "theme", "list"),
                verdict="allow",
                exit_code=0,
                stdout="catppuccin\ntokyo-night\n",
                executed=True,
            )

    monkeypatch.setattr(mcp, "_theme_operations", lambda: FakeOperations())
    result = mcp.omarchy_theme_list()

    assert result == {
        "themes": ["catppuccin", "tokyo-night"],
        "executed": True,
        "exit_code": 0,
        "verdict": "allow",
        "reason": "",
    }


def test_theme_set_adapter_preserves_verification_boundary(monkeypatch) -> None:
    mutation = OmarchyCommandResult(
        command=("omarchy", "theme", "set", "catppuccin"),
        verdict="require_human_validation",
        exit_code=None,
        executed=False,
        reason="human approval required",
    )
    typed = OmarchyThemeResult(name="catppuccin", command=mutation)

    class FakeOperations:
        def set_theme(self, name: str):
            assert name == "catppuccin"
            return typed

    monkeypatch.setattr(mcp, "_theme_operations", lambda: FakeOperations())
    result = mcp.omarchy_theme_set("catppuccin")

    assert result["name"] == "catppuccin"
    assert result["executed"] is False
    assert result["verified"] is False
    assert result["verification"] is None
    assert result["mutation"]["verdict"] == "require_human_validation"


class _FakeCommandExecutor:
    def __init__(self, resultat: OmarchyCommandResult, *, argv_recus: list) -> None:
        self._resultat = resultat
        self._argv_recus = argv_recus

    def execute(self, args, *, project_id=None, task_id=None, timeout_seconds=120.0, verifier=None):
        self._argv_recus.append(tuple(args))
        if verifier is not None:
            verifie, detail = verifier(self._resultat)
            from dataclasses import replace
            return replace(self._resultat, verified=verifie, verification_detail=detail)
        return self._resultat


def test_plugin_install_absent_sans_service_lie(monkeypatch) -> None:
    # Explicit, not ambient: real app bootstrap (TestClient(app) elsewhere
    # in the suite) binds a real service into the process-wide singleton
    # exactly once, so "no service bound" can't be assumed from a fresh
    # process — it has to be forced, like every sibling test in this file
    # that monkeypatches get_runtime_service.
    monkeypatch.setattr(mcp, "get_runtime_service", lambda: None)
    result = mcp.omarchy_plugin_install("https://example.invalid/plugin.git")

    assert result["executed"] is False
    assert result["verdict"] == "deny"


def test_plugin_install_transmet_l_url_et_le_flag_enable(monkeypatch, tmp_path) -> None:
    argv_recus: list = []
    resultat = OmarchyCommandResult(
        command=("omarchy", "plugin", "add"), verdict="allow", exit_code=0, executed=True)
    executor = _FakeCommandExecutor(resultat, argv_recus=argv_recus)

    class FakeService:
        command_executor = executor

    monkeypatch.setattr(mcp, "get_runtime_service", lambda: FakeService())
    monkeypatch.setattr(mcp, "plugin_inventory", lambda: {"plugins": []})

    mcp.omarchy_plugin_install("https://example.invalid/plugin.git", enable=True)

    assert argv_recus == [("plugin", "add", "https://example.invalid/plugin.git",
                            "--enable", "--yes")]


def test_plugin_install_verifie_par_l_inventaire_avant_apres(monkeypatch) -> None:
    resultat = OmarchyCommandResult(
        command=("omarchy", "plugin", "add"), verdict="allow", exit_code=0, executed=True)

    class FakeService:
        command_executor = _FakeCommandExecutor(resultat, argv_recus=[])

    monkeypatch.setattr(mcp, "get_runtime_service", lambda: FakeService())

    inventaires = [{"plugins": [{"name": "existant"}]},
                   {"plugins": [{"name": "existant"}, {"name": "nouveau-plugin"}]}]
    monkeypatch.setattr(mcp, "plugin_inventory", lambda: inventaires.pop(0))

    result = mcp.omarchy_plugin_install("https://example.invalid/plugin.git")

    assert result["verified"] is True
    assert "nouveau-plugin" in result["verification_detail"]


def test_plugin_install_non_verifie_si_rien_de_nouveau(monkeypatch) -> None:
    resultat = OmarchyCommandResult(
        command=("omarchy", "plugin", "add"), verdict="allow", exit_code=0, executed=True)

    class FakeService:
        command_executor = _FakeCommandExecutor(resultat, argv_recus=[])

    monkeypatch.setattr(mcp, "get_runtime_service", lambda: FakeService())
    monkeypatch.setattr(mcp, "plugin_inventory", lambda: {"plugins": [{"name": "existant"}]})

    result = mcp.omarchy_plugin_install("https://example.invalid/plugin.git")

    assert result["verified"] is False
