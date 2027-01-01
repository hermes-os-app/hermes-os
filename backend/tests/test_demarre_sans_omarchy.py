"""Hermes OS doit démarrer sur un Linux sans Omarchy.

La feuille de route affirmait que « le produit ne démarre pas sans lui ». Essayé le 2026-12-23, dossiers d'Omarchy
masqués et commandes hors du PATH : c'était faux, les 326 routes répondaient. Ce test garde ce résultat, car sur la
machine de l'opérateur Omarchy est toujours là et une dépendance nouvelle ne se verrait nulle part.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from backend.tests.test_smoke_live_server import HTTP, REPO_ROOT, STARTUP_TIMEOUT, _drain_in_background, _free_port

MASQUES = [Path("/usr/share/omarchy"), *(Path.home() / d for d in (".config/omarchy", ".local/state/omarchy", ".config/hypr"))]


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="bubblewrap absent : rien ne peut masquer Omarchy")
def test_le_serveur_demarre_et_sert_l_ecran_sans_omarchy(tmp_path):
    commandes = tmp_path / "bin"
    commandes.mkdir()
    for f in Path("/usr/bin").iterdir():
        if not f.name.startswith(("omarchy", "hypr")):
            (commandes / f.name).symlink_to(f)
    masques = [m for d in MASQUES if d.is_dir() for m in ("--tmpfs", str(d))]
    env = {k: v for k, v in os.environ.items() if k not in ("OMARCHY_PATH", "HYPRLAND_INSTANCE_SIGNATURE")}
    env |= {"PATH": str(commandes), "SQLITE_PATH": str(tmp_path / "essai.db"), "CHROMA_PATH": str(tmp_path / "chroma")}
    port = _free_port()
    serveur = subprocess.Popen(  # noqa: S603 - argv fixe, test seulement
        [shutil.which("bwrap"), "--die-with-parent", "--bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc",
         *masques, sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port),
         "--log-level", "warning"],
        cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    sortie = _drain_in_background(serveur, keep_last=200)
    base = f"http://127.0.0.1:{port}"
    try:
        fin = time.monotonic() + STARTUP_TIMEOUT
        while True:
            assert serveur.poll() is None, f"arrêté au démarrage :\n{''.join(sortie)}"
            assert time.monotonic() < fin, "le serveur n'a pas répondu"
            try:
                if HTTP.get(f"{base}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        for route in ("/bridge/omarchy/environment", "/bridge/omarchy/theme/colors", "/security/autonomy", "/models"):
            assert HTTP.get(base + route, timeout=20).status_code < 500, route
    finally:
        serveur.terminate()
        try:
            serveur.wait(timeout=15)
        except subprocess.TimeoutExpired:
            serveur.kill()
