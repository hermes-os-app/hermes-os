"""L'environnement restreint des commandes Omarchy garde `OMARCHY_PATH`.

Incident nommé (tour des vues, 2026-09-28) : `omarchy-theme-list` lit
`$OMARCHY_PATH/themes/`. Filtrée par `restricted_runtime_environment`, la
variable manquait, la commande sortait 0 avec une sortie vide et le panneau
Thèmes de la vue Omarchy restait vide — sans une erreur nulle part.
"""
from backend.integrations.omarchy import environment
from backend.integrations.omarchy.environment import restricted_runtime_environment


def test_inherited_omarchy_path_is_kept():
    env = restricted_runtime_environment({"PATH": "/usr/bin", "OMARCHY_PATH": "/opt/omarchy", "SECRET": "x"})
    assert env["OMARCHY_PATH"] == "/opt/omarchy"
    assert "SECRET" not in env


def test_missing_omarchy_path_falls_back_to_the_standard_install(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "_DEFAULT_OMARCHY_PATH", tmp_path)
    assert restricted_runtime_environment({"PATH": "/usr/bin"})["OMARCHY_PATH"] == str(tmp_path)


def test_no_omarchy_anywhere_sets_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "_DEFAULT_OMARCHY_PATH", tmp_path / "absent")
    assert "OMARCHY_PATH" not in restricted_runtime_environment({"PATH": "/usr/bin"})
