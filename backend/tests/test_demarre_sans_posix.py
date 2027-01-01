"""Le backend doit démarrer sur un système sans `fcntl`, `resource` ni `SIGKILL` : Windows.

Le 2026-12-23, l'installeur Windows existait, ses tests passaient, et le backend n'aurait pas démarré : `import fcntl` en
tête d'un module, `signal.SIGKILL` en valeur par défaut d'une fonction. Rien ne le montrait depuis Linux. Le vrai essai
tourne sur une machine Windows (`.github/workflows/windows.yml`) ; celui-ci le voit avant de pousser.
"""
from __future__ import annotations

import os
import subprocess
import sys

from backend.tests.test_smoke_live_server import HTTP, REPO_ROOT, STARTUP_TIMEOUT, _drain_in_background, _free_port

#: `asyncio` et `subprocess` sont chargés avant : sous Linux, eux-mêmes ont besoin de ces modules.
AMPUTER = """
import sys, asyncio, subprocess, multiprocessing, concurrent.futures, os, signal, tempfile, uvicorn, psutil, selectors, socket
class Absent:
    def find_spec(self, nom, chemin=None, cible=None):
        if nom in {"fcntl", "resource", "pwd", "grp", "termios", "pty", "tty", "syslog", "posix_ipc"}:
            origine = sys._getframe(1)
            while origine and "importlib" in origine.f_code.co_filename: origine = origine.f_back
            if origine and "/backend/" in origine.f_code.co_filename and "site-packages" not in origine.f_code.co_filename:
                raise ModuleNotFoundError(f"{nom} n'existe pas sous Windows ({origine.f_code.co_filename})")
for nom in ("fcntl", "resource", "pwd", "grp", "termios", "pty", "tty", "syslog"): sys.modules.pop(nom, None)
sys.meta_path.insert(0, Absent())
for nom in ("SIGKILL", "SIGHUP", "SIGUSR1", "SIGUSR2", "SIGALRM"): delattr(signal, nom)
for nom in ("killpg", "getpgrp", "getpgid", "setsid", "getuid", "geteuid", "getloadavg", "statvfs"): delattr(os, nom)
uvicorn.run("backend.main:app", host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
"""


def test_le_serveur_demarre_sans_les_fonctions_propres_a_linux(tmp_path):
    import time

    import httpx

    port = _free_port()
    env = {**os.environ, "SQLITE_PATH": str(tmp_path / "essai.db"), "CHROMA_PATH": str(tmp_path / "chroma"),
           "HERMES_DATA_DIR": str(tmp_path / "etat")}
    serveur = subprocess.Popen([sys.executable, "-c", AMPUTER, str(port)], cwd=str(REPO_ROOT), env=env,  # noqa: S603
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    sortie = _drain_in_background(serveur, keep_last=200)
    try:
        fin = time.monotonic() + STARTUP_TIMEOUT
        while True:
            assert serveur.poll() is None, f"arrêté au démarrage :\n{''.join(sortie)}"
            assert time.monotonic() < fin, f"le serveur n'a pas répondu :\n{''.join(sortie)}"
            try:
                if HTTP.get(f"http://127.0.0.1:{port}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        for route in ("/security/autonomy", "/models", "/projects", "/system/runtime-services"):
            assert HTTP.get(f"http://127.0.0.1:{port}{route}", timeout=20).status_code < 500, route
    finally:
        serveur.kill()
        serveur.wait(timeout=15)
