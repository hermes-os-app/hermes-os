"""Chemins absolus étrangers : ne jamais les réinterpréter comme relatifs.

Le workspace peut être exécuté sous Linux alors qu'un agent manipule une
représentation Windows, et inversement. La résolution doit préserver toute
forme reconnue comme absolue lorsque `pathlib` de l'OS courant ne sait pas
l'interpréter.
"""
from __future__ import annotations

from pathlib import Path

from backend.tools.workspace_chat_tools import resolve_in_project


def test_chemin_windows_avec_anti_slashs_reste_intact(tmp_path):
    racine = tmp_path / "workspace"
    racine.mkdir()
    dehors = r"C:\Windows\System32\drivers\etc\hosts"

    assert resolve_in_project(str(racine), dehors) == dehors


def test_chemin_windows_avec_slashs_reste_intact(tmp_path):
    racine = tmp_path / "workspace"
    racine.mkdir()
    dehors = "C:/Windows/System32/drivers/etc/hosts"

    assert resolve_in_project(str(racine), dehors) == dehors


def test_chemin_unc_reste_intact(tmp_path):
    racine = tmp_path / "workspace"
    racine.mkdir()
    dehors = r"\\server\share\file.txt"

    assert resolve_in_project(str(racine), dehors) == dehors


def test_chemin_absolu_unix_hors_racine_reste_intact(tmp_path):
    racine = tmp_path / "workspace"
    racine.mkdir()
    dehors = str(tmp_path / "outside.txt")

    assert Path(dehors).is_absolute()
    assert resolve_in_project(str(racine), dehors) == dehors
