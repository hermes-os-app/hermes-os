"""Le pouls de la barre du haut se relit toutes les 0,5 s (demande du 2026-10-28).

Mesuré avant : `GET /runtime/resources` 116 ms (`rocm-smi` 77 à 140 ms, carte réveillée) avec un cache de 2 s, et
`system.metrics` 155 ms toutes les 2 s. À 0,5 s, ces chemins auraient saturé un cœur. Les relevés rapides ne
lisent que sysfs et /proc ; ce que ces tests tiennent, c'est que le chemin lent ne revienne pas dedans.
"""
from __future__ import annotations

import asyncio
import inspect

from backend.api.routes import ws
from backend.monitoring.gpu_monitor import GpuMonitor, GpuStats, get_gpu_monitor
from backend.runtime.resources import routes
from backend.runtime.resources.resource_manager import ResourceManager


def test_la_route_du_pouls_ne_passe_pas_par_les_sondes_lentes():
    assert "get_pouls" in inspect.getsource(routes.get_pouls)
    source = inspect.getsource(ResourceManager.get_pouls)
    assert "_try_rocm_smi" not in source and "get_gpu_info" not in source and ".poll()" not in source
    assert "self.get_status()" in source  # repli seulement, sans compteur physique


def test_le_canal_de_metriques_tourne_a_demi_seconde_sur_le_releve_rapide():
    assert ws.METRICS_INTERVAL_SECONDS <= 0.5
    assert "snapshot_rapide" in inspect.getsource(ws._metrics_ticker)


def test_le_releve_rapide_ne_relance_pas_le_releve_complet(monkeypatch):
    moniteur = get_gpu_monitor()
    appels = {"complet": 0}
    complet = moniteur.snapshot

    async def compte():
        appels["complet"] += 1
        return await complet()

    monkeypatch.setattr(moniteur, "snapshot", compte)
    monkeypatch.setattr(moniteur, "_lire_gpu_rapide",
                        lambda: GpuStats(vram_used_gb=1.0, vram_total_gb=16.0, temp_c=50.0, load_pct=3.0))

    async def rafale():
        for _ in range(5):
            await moniteur.snapshot_rapide()

    asyncio.run(rafale())
    assert appels["complet"] <= 1
    assert isinstance(moniteur, GpuMonitor)
