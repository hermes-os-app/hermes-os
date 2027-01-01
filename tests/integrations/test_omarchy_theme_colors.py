from __future__ import annotations

from pathlib import Path

from backend.integrations.omarchy.environment import OmarchyEnvironment
from backend.integrations.omarchy.theme_colors import read_theme_palette


def make_environment(tmp_path: Path) -> OmarchyEnvironment:
    themes = tmp_path / ".config" / "omarchy" / "themes" / "Tokyo-Night"
    themes.mkdir(parents=True)
    return OmarchyEnvironment(
        detected=True,
        omarchy_path=tmp_path / "usr" / "share" / "omarchy",
        hermes_home=tmp_path / ".hermes",
        skill_dir=tmp_path / ".hermes" / "skills" / "omarchy",
        skill_file=tmp_path / ".hermes" / "skills" / "omarchy" / "SKILL.md",
        cli_path=Path("/usr/bin/omarchy"),
        config_roots=(tmp_path / ".config" / "omarchy",),
        protected_roots=(tmp_path / "usr" / "share" / "omarchy",),
        profile_skill_dirs=(),
    )


def test_reads_semantic_palette_from_user_theme(tmp_path: Path, monkeypatch) -> None:
    env = make_environment(tmp_path)
    theme_file = tmp_path / ".config" / "omarchy" / "themes" / "Tokyo-Night" / "colors.toml"
    theme_file.write_text(
        'mode = "dark"\naccent = "#7AA2F7"\nbackground = "#1A1B26"\n'
        'foreground = "#A9B1D6"\nred = "#F7768E"\ngreen = "#9ECE6A"\nyellow = "#E0AF68"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    palette = read_theme_palette(env, "Tokyo-Night")

    assert palette.available is True
    assert palette.mode == "dark"
    assert palette.colors["accent"] == "#7AA2F7"
    assert palette.colors["background"] == "#1A1B26"


def test_rejects_path_like_theme_name(tmp_path: Path) -> None:
    env = make_environment(tmp_path)
    palette = read_theme_palette(env, "../secrets")

    assert palette.available is False
    assert palette.source is None


def test_palette_active_lue_sans_commande_quand_aegis_bloque_le_cli(tmp_path: Path, monkeypatch) -> None:
    """2026-09-27 : `omarchy theme current` exige une validation humaine ;
    le nom revenait vide et l'interface ignorait le thème Osaka Jade."""
    from backend.integrations.omarchy.theme_colors import read_active_palette

    env = make_environment(tmp_path)
    etat = tmp_path / ".local" / "state" / "omarchy" / "current"
    (etat / "theme").mkdir(parents=True)
    (etat / "theme.name").write_text("osaka-jade\n", encoding="utf-8")
    (etat / "theme" / "colors.toml").write_text(
        'mode = "dark"\naccent = "#509475"\nbackground = "#111c18"\n', encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    palette = read_active_palette(env, "")

    assert palette.available is True
    assert palette.theme == "osaka-jade"
    assert palette.colors["accent"] == "#509475"


def test_palette_active_refuse_un_nom_d_etat_en_forme_de_chemin(tmp_path: Path, monkeypatch) -> None:
    from backend.integrations.omarchy.theme_colors import read_active_palette

    env = make_environment(tmp_path)
    etat = tmp_path / ".local" / "state" / "omarchy" / "current"
    (etat / "theme").mkdir(parents=True)
    (etat / "theme.name").write_text("../secrets", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    assert read_active_palette(env, "").available is False
