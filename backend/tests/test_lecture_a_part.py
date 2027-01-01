"""Cinq lectures figeaient le serveur jusqu'à 450 ms, redemandées toutes les quelques secondes (audit C3, 2026-12-23)."""
from __future__ import annotations

import asyncio
import time

import pytest

from backend.api import lecture_a_part as lap


@pytest.fixture(autouse=True)
def _vide():
    lap.oublier()
    yield
    lap.oublier()


def test_la_boucle_continue_pendant_une_lecture_lente():
    async def jouer():
        battements = 0

        async def battre():
            nonlocal battements
            while True:
                await asyncio.sleep(0.01)
                battements += 1

        t = asyncio.create_task(battre())
        await lap.lire_a_part("lente", lambda: time.sleep(0.2), 1)
        t.cancel()
        return battements

    assert asyncio.run(jouer()) >= 10


def test_dix_ecrans_ouverts_ensemble_ne_calculent_qu_une_fois():
    appels = []

    async def jouer():
        return await asyncio.gather(*[lap.lire_a_part("x", lambda: (appels.append(1), time.sleep(0.05), 7)[2], 5) for _ in range(10)])

    assert asyncio.run(jouer()) == [7] * 10 and len(appels) == 1


def test_un_echec_n_est_pas_garde_et_un_geste_rafraichit():
    valeurs = iter([1, 2])

    def lire():
        return next(valeurs)

    def rate():
        raise OSError("éteint")

    async def jouer():
        with pytest.raises(OSError):
            await lap.lire_a_part("services", rate, 60)
        a = await lap.lire_a_part("services", lire, 60)
        b = await lap.lire_a_part("services", lire, 60)
        lap.oublier("services")
        return a, b, await lap.lire_a_part("services", lire, 60)

    assert asyncio.run(jouer()) == (1, 1, 2)
