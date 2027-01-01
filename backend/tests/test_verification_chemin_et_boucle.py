"""m4 du 2026-11-14 : l'agent a appelé `verification_run(repo_path=".", runner="pytest")` pendant une revue.

`"."` a été résolu depuis le dossier du backend, c'est-à-dire le dépôt Hermes OS lui-même : la suite complète (13 min,
12 Gio, sans plafond mémoire) est partie, et l'API entière a cessé de répondre, parce que l'outil MCP synchrone tenait la
boucle d'événements. Le suivi du banc est tombé en délai dépassé.
"""
from __future__ import annotations

import asyncio
import inspect
import threading
import time

from backend.tools import verification


class _AegisQuiAutorise:
    def __init__(self) -> None:
        self.appels = 0

    def evaluate(self, requete):  # pragma: no cover - ne doit jamais être atteint
        self.appels += 1
        raise AssertionError("un chemin relatif ne doit pas arriver jusqu'à Aegis")


def test_un_chemin_relatif_est_refuse_avant_tout_lancement():
    aegis = _AegisQuiAutorise()
    nom = next(iter(verification._load_runners()))
    r = verification.run(aegis, ".", nom)
    assert r.ran is False
    assert "absolu" in (r.reason or "")
    assert aegis.appels == 0


def test_la_verification_ne_tient_pas_la_boucle_du_backend(monkeypatch):
    from backend.mcp_server import server

    assert inspect.iscoroutinefunction(server.verification_run)
    debut = threading.Event()

    def lent(*a, **k):
        debut.set()
        time.sleep(0.5)
        return verification.VerificationResult(ran=False, runner="x", kind="test", reason="lent")

    monkeypatch.setattr(server.verification, "run", lent)
    monkeypatch.setattr(server, "_aegis", lambda: None)

    async def scenario():
        tache = asyncio.create_task(server.verification_run("/tmp", "x"))
        await asyncio.to_thread(debut.wait, 2)
        t = time.monotonic()
        await asyncio.sleep(0.01)  # la boucle doit rester libre pendant que le runner tourne
        libre = time.monotonic() - t
        await tache
        return libre

    assert asyncio.run(scenario()) < 0.2
