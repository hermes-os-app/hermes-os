"""Environnement minimal et arbre tué (§9.3 Lot C, item 12).

Les incidents empêchés :

* un agent lancé avec `os.environ.copy()` recevait tout ce que portait le
  backend — les clés d'API que §9.4 y amène comprises ;
* `proc.kill()` tuait le Python de l'agent, pas ce qu'il avait lancé :
  une commande de terminal ou un serveur MCP en stdio survivait,
  rattaché à systemd, jusqu'à l'arrêt du service.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time

import pytest

from backend.security import sous_processus as sp

# Un parent qui lance un petit-enfant durable, écrit son pid, puis attend.
_PARENT = (
    "import subprocess, sys, time\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "print(p.pid, flush=True)\n"
    "time.sleep(60)\n"
)


def _vivant(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Un zombie répond encore à kill(0) ; il est mort pour ce qui compte.
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    # `ProcessLookupError` aussi : le processus peut disparaître entre
    # l'ouverture de /proc/<pid>/stat et sa lecture, qui lève alors ESRCH.
    # Mesuré 2026-09-30 : 1 rouge sur ~30 passes, le processus était bien
    # mort — un faux échec de l'instrument, pas du code testé.
    except (FileNotFoundError, ProcessLookupError):
        return False


# 15 s de marge. Le rouge isolé d'abord attribué à la charge venait en fait
# de l'ESRCH de `_vivant` ci-dessus (mesuré ensuite, 1 sur ~30).
def _attendre_mort(pid: int, delai: float = 15.0) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if not _vivant(pid):
            return True
        time.sleep(0.05)
    return False


def test_aucun_secret_ne_passe_la_liste_blanche():
    base = {"PATH": "/usr/bin", "HOME": "/home/x", "LC_TIME": "fr_FR",
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "OPENROUTER_API_KEY": "sk-or-secret", "ANTHROPIC_API_KEY": "sk-ant",
            "HERMES_API_TOKEN": "jeton", "AWS_SECRET_ACCESS_KEY": "aws",
            "LD_PRELOAD": "/tmp/x.so", "PYTHONPATH": "/tmp/pirate"}
    env = sp.environnement_minimal(base=base)
    assert env == {"PATH": "/usr/bin", "HOME": "/home/x", "LC_TIME": "fr_FR",
                   "XDG_RUNTIME_DIR": "/run/user/1000"}


def test_les_ajouts_explicites_passent_et_l_emportent():
    env = sp.environnement_minimal({"OPENAI_API_KEY": "local", "PATH": "/a"},
                                   base={"PATH": "/usr/bin"})
    assert env == {"OPENAI_API_KEY": "local", "PATH": "/a"}


def test_l_operateur_peut_nommer_une_variable():
    base = {"HERMES_AGENT_ENV_ALLOWLIST": "MA_VAR, $pas-un-nom", "MA_VAR": "1",
            "AUTRE": "2"}
    assert sp.environnement_minimal(base=base) == {"MA_VAR": "1"}


def test_terminer_groupe_tue_aussi_les_petits_enfants():
    proc = subprocess.Popen([sys.executable, "-c", _PARENT],
                            stdout=subprocess.PIPE, text=True, **sp.GROUPE_PROPRE)
    petit = int(proc.stdout.readline())
    assert _vivant(petit)
    sp.terminer_groupe(proc, delai=5)
    assert proc.poll() is not None
    assert _attendre_mort(petit), "le petit-enfant a survécu au parent"


def test_temoin_proc_kill_laisse_le_petit_enfant():
    """Le défaut lui-même, mesuré : sans groupe, `kill()` orpheline."""
    proc = subprocess.Popen([sys.executable, "-c", _PARENT],
                            stdout=subprocess.PIPE, text=True)
    petit = int(proc.stdout.readline())
    proc.kill()
    proc.wait()
    try:
        assert not _attendre_mort(petit, delai=0.5)
    finally:
        os.kill(petit, 9)


def test_terminer_groupe_async_tue_aussi_les_petits_enfants():
    async def scenario() -> int:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", _PARENT, stdout=asyncio.subprocess.PIPE,
            **sp.GROUPE_PROPRE)
        petit = int((await proc.stdout.readline()).decode())
        assert _vivant(petit)
        await sp.terminer_groupe_async(proc, delai=5)
        return petit

    petit = asyncio.run(scenario())
    assert _attendre_mort(petit)



def test_executer_groupe_tue_les_petits_enfants_au_delai(tmp_path):
    """L'écart que laissait `subprocess.run` pour la sonde agentique et
    oh-my-pi : au délai, seul l'enfant direct mourait."""
    fichier_pid = tmp_path / "petit"
    parent = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(fichier_pid)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        sp.executer_groupe([sys.executable, "-c", parent], timeout=2,
                           capture_output=True, text=True)
    petit = int(fichier_pid.read_text())
    assert _attendre_mort(petit), "le petit-enfant a survécu au délai"


def test_temoin_subprocess_run_laisse_le_petit_enfant_au_delai(tmp_path):
    """Le défaut lui-même, mesuré : `subprocess.run(timeout=…)` orpheline."""
    fichier_pid = tmp_path / "petit"
    parent = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(fichier_pid)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        subprocess.run([sys.executable, "-c", parent], timeout=2)
    petit = int(fichier_pid.read_text())
    try:
        assert not _attendre_mort(petit, delai=0.5)
    finally:
        os.kill(petit, 9)


def test_executer_groupe_rend_ce_que_rendrait_subprocess_run():
    r = sp.executer_groupe(
        [sys.executable, "-c", "import sys; print('sortie'); print('err', file=sys.stderr); sys.exit(3)"],
        capture_output=True, text=True, timeout=30, env=sp.environnement_minimal())
    assert (r.returncode, r.stdout, r.stderr) == (3, "sortie\n", "err\n")
    r = sp.executer_groupe([sys.executable, "-c", "print(input())"],
                           input="écho", capture_output=True, text=True,
                           encoding="utf-8", timeout=30)
    assert r.stdout == "écho\n"


def test_sous_windows_l_agent_connait_son_dossier(monkeypatch):
    """Essai du 2026-12-24 : sans HERMES_HOME, l'agent prenait `%LOCALAPPDATA%\\hermes` et mourait au premier lancement."""
    from pathlib import Path

    from backend.security import sous_processus
    from backend.security.sous_processus import environnement_minimal

    monkeypatch.setattr(sous_processus, "WINDOWS", True)
    assert environnement_minimal(base={})["HERMES_HOME"] == str(Path.home() / ".hermes")
    assert environnement_minimal(base={"HERMES_HOME": "D:/agent"})["HERMES_HOME"] == "D:/agent"
    assert environnement_minimal({"HERMES_HOME": "E:/banc"}, base={})["HERMES_HOME"] == "E:/banc"

    monkeypatch.setattr(sous_processus, "WINDOWS", False)
    assert "HERMES_HOME" not in environnement_minimal(base={})
