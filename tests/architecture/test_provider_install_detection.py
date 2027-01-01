"""Tests for real installation detection (R-006 Phase 6).

Before this, ``is_installed()`` returned True merely because a package
runner (omp/bunx/npx) existed on PATH — never because the actual package
was confirmed to run. Real subprocess calls are monkeypatched here; no
real omp CLI is required for these tests to be meaningful.

KlaatCode's identical test class was removed with the KlaatCode
integration itself (2026-09-18): it requires a paid KlaatAI subscription
to do anything beyond `--version`, which this environment does not have —
see the module docstring of ohmypi_client.py for the equivalent, now-real
Oh My Pi integration that replaced it.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.tools.connectors.oh_my_pi import ohmypi_client
from backend.tools.connectors.oh_my_pi.ohmypi_client import OhMyPiClient


def _fake_run(*, returncode: int, stdout: str = "", stderr: str = ""):
    def run(cmd, **kwargs):
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
    return run


class TestOhMyPiRealInstallDetection:
    @pytest.fixture
    def client(self, monkeypatch):
        # Kill switch (2026-09-19, ohmypi_client.py) disables detection by
        # default so nothing calls the real CLI unsupervised — these tests
        # exercise the detection *logic* itself against a fully mocked
        # `executer_groupe`, never a real process, so re-enabling here is safe.
        # 2026-09-30 : ils remplaçaient `subprocess.run`, que le client
        # n'appelle plus — le vrai `npx --yes @oh-my-pi/pi-coding-agent
        # --version` a alors tourné pendant la suite. Le conftest racine
        # interdit désormais ce lancement à tout test qui ne le remplace pas.
        monkeypatch.setattr(
            "backend.tools.connectors.oh_my_pi.ohmypi_client._ENABLED", True)
        monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/npx" if name in ("npx", "bunx") else None)
        return OhMyPiClient()

    def test_real_npm_resolution_failure_is_not_installed(self, client, monkeypatch):
        """Mirrors the actual observed failure: `omp` is a real npm package,
        `npx omp` exists as a runner, but the package has no runnable
        executable — "could not determine executable to run"."""
        monkeypatch.setattr(
            ohmypi_client, "executer_groupe",
            _fake_run(returncode=1, stderr="npm error could not determine executable to run"),
        )
        assert client._candidate_located() is True
        assert client.is_installed() is False

    def test_real_successful_probe_marks_installed(self, client, monkeypatch):
        monkeypatch.setattr(ohmypi_client, "executer_groupe", _fake_run(returncode=0, stdout="1.0.0\n"))
        assert client.is_installed() is True
        assert client.get_version() == "1.0.0"

    def test_failing_probe_is_retried_only_after_cooldown(self, client, monkeypatch):
        calls = {"n": 0}

        def counting_run(cmd, **kwargs):
            calls["n"] += 1
            return SimpleNamespace(returncode=1, stdout="", stderr="not found")

        monkeypatch.setattr(ohmypi_client, "executer_groupe", counting_run)
        client._HEALTH_CHECK_COOLDOWN_S = 9999

        for _ in range(20):
            assert client.is_installed() is False

        assert calls["n"] == 1
