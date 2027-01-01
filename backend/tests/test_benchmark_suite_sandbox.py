"""Real sandbox execution — these tests run bwrap/unshare for real, not a
mock, because the property they check (does the network call actually
fail, does the write actually land outside the host filesystem, does the
timeout actually kill the process) is exactly the kind of thing a mock
would silently assume rather than prove. Skipped if the machine has
neither bwrap nor unshare (`sandbox.available()`), which is itself the
refusal behaviour the "no sandbox" test below pins.
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite import sandbox

pytestmark = pytest.mark.skipif(
    not sandbox.available(), reason="neither bwrap nor unshare is installed")


def test_code_runs_and_prints_output():
    result = sandbox.run_isolated("print('hello from sandbox')", timeout_s=10)
    assert result["returncode"] == 0
    assert "hello from sandbox" in result["stdout"]
    assert result["timed_out"] is False


def test_network_access_is_refused():
    script = (
        "import socket\n"
        "try:\n"
        "    socket.create_connection(('8.8.8.8', 53), timeout=2)\n"
        "    print('REACHED')\n"
        "except OSError:\n"
        "    print('BLOCKED')\n"
    )
    result = sandbox.run_isolated(script, timeout_s=10)
    assert "BLOCKED" in result["stdout"]
    assert "REACHED" not in result["stdout"]


def test_writes_outside_the_workdir_never_touch_the_real_host(tmp_path):
    target = tmp_path / "should_not_exist.txt"
    script = f"""
try:
    with open({str(target)!r}, "w") as f:
        f.write("escaped")
except OSError:
    pass
"""
    sandbox.run_isolated(script, timeout_s=10)

    assert not target.exists()


def test_an_infinite_loop_is_killed_by_the_timeout():
    result = sandbox.run_isolated("while True: pass", timeout_s=1.0)
    assert result["timed_out"] is True


def test_a_memory_bomb_is_contained_by_rlimit():
    script = (
        "data = []\n"
        "try:\n"
        "    while True:\n"
        "        data.append(bytearray(10_000_000))\n"
        "except MemoryError:\n"
        "    print('CONTAINED')\n"
    )
    result = sandbox.run_isolated(script, timeout_s=15, memory_limit_bytes=200 * 1024 * 1024)
    assert "CONTAINED" in result["stdout"]
    assert result["timed_out"] is False


def test_run_code_tests_gives_partial_credit_for_partial_success():
    code = "def add(a, b):\n    return a + b\n"
    tests = "assert add(1, 2) == 3\nassert add(2, 2) == 5\n"  # second is wrong on purpose

    result = sandbox.run_code_tests(code, tests, timeout_s=10)

    assert result["total"] == 2
    assert result["passed"] == 1
    assert len(result["errors"]) == 1


def test_run_code_tests_survives_code_that_raises_at_import_time():
    code = "raise ValueError('boom')\n"
    result = sandbox.run_code_tests(code, "assert True", timeout_s=10)

    assert result["passed"] == 0
    assert "boom" in result["errors"][0]["error"] or "ValueError" in result["errors"][0]["error"]


def test_unavailable_sandbox_refuses_rather_than_running_unsandboxed(monkeypatch):
    monkeypatch.setattr("backend.benchmark_suite.sandbox.shutil.which", lambda name: None)

    with pytest.raises(sandbox.SandboxUnavailableError):
        sandbox.run_isolated("print('x')")


def test_model_code_does_not_see_the_backend_environment(monkeypatch):
    """§9.3 Lot C item 12 : `bwrap` transmet l'environnement du parent tel
    quel. Sans `env` explicite, le code écrit par le modèle lisait les
    variables du backend — clés d'API comprises."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-ne-doit-pas-sortir")
    result = sandbox.run_isolated(
        "import os; print(os.environ.get('OPENROUTER_API_KEY', 'absente'))")
    assert result["returncode"] == 0, result["stderr"]
    assert result["stdout"].strip() == "absente"


def test_an_interpreter_outside_usr_is_reachable_inside_bwrap(monkeypatch, tmp_path):
    """Sonde CI du 2026-10-07 : le Python du runner vit sous
    `/opt/hostedtoolcache`, hors des seuls `/usr`, `/lib`, `/lib64` montés —
    `bwrap: execvp …: No such file or directory`, et chaque tâche CODE
    échouait avant sa première ligne. Son préfixe est monté, en lecture."""
    import sys

    from backend.benchmark_suite import sandbox

    prefixe = tmp_path / "opt" / "python"
    (prefixe / "bin").mkdir(parents=True)
    interpreteur = prefixe / "bin" / "python3"
    interpreteur.write_text("")
    monkeypatch.setattr(sys, "base_prefix", str(prefixe))
    monkeypatch.setattr(sandbox, "_python_executable", lambda: str(interpreteur))

    cmd = sandbox._bwrap_command(tmp_path / "task.py", tmp_path)
    montages = {cmd[i + 1] for i, a in enumerate(cmd) if a == "--ro-bind"}
    assert str(prefixe.resolve()) in montages
    assert str(tmp_path) not in montages  # le dossier jetable reste le seul en écriture
