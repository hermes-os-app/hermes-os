"""Un llama-server occupé fait attendre la tâche, il ne change pas son modèle.

Incident du 2026-10-07 (objectif « site vitrine Hermes OS ») : la routine
« Briefing quotidien » tenait llama-server ; la première tâche, recommandée
sur qwen3.8-27b, a vu son bail refusé après 20 s, et la reprise est partie
sur lfm2.5-8b (`_local_fallback_for`). Un refus d'**occupation** est
transitoire — seul un refus de **réservation** (la carte ne porterait pas
le modèle) justifie de changer de modèle.
"""
from __future__ import annotations

import types

import pytest

from backend.execution.task_executor import RealTaskExecutor, RuntimeUnavailableError
from backend.runtime.execution_lease import BailOccupe, BailRefuse


class _Ordo:
    def __init__(self, erreurs: list[Exception]) -> None:
        self.erreurs, self.appels = list(erreurs), 0

    def accorder(self, **kwargs):
        self.appels += 1
        if self.erreurs:
            raise self.erreurs.pop(0)
        return "bail-accorde"


def _executeur(ordo: _Ordo, attente_s: float) -> RealTaskExecutor:
    ex = RealTaskExecutor.__new__(RealTaskExecutor)
    ex._resource_manager = object()
    ex._vram_gb_for = lambda m: 14.16
    ex._vram_wait_s = 0.0
    ex._attente_occupation_s = attente_s
    ex._lease_broker = lambda: object()
    ex._ordonnanceur = lambda: ordo
    decision = types.SimpleNamespace(model="qwen3.8-27b-iq3s-mtp-64k", task_type="code", reason="")
    ex._construire_le_lease = lambda m, s, n: types.SimpleNamespace(decision=decision)
    return ex


def _occupe() -> BailOccupe:
    return BailOccupe("llama-server sert ornith pour « routines_agent »", tenant_source="routines_agent")


def test_un_bail_occupe_attend_son_tour_sur_le_meme_modele() -> None:
    ordo = _Ordo([_occupe(), _occupe()])
    assert _executeur(ordo, attente_s=60.0)._admettre_et_reserver("qwen3.8-27b-iq3s-mtp-64k") == "bail-accorde"
    assert ordo.appels == 3


def test_l_attente_est_bornee() -> None:
    ordo = _Ordo([_occupe()] * 3)
    with pytest.raises(RuntimeUnavailableError, match="routines_agent"):
        _executeur(ordo, attente_s=0.0)._admettre_et_reserver("qwen3.8-27b-iq3s-mtp-64k")


def test_un_refus_de_reservation_rend_la_main_tout_de_suite() -> None:
    ordo = _Ordo([BailRefuse("réservation refusée : VRAM would reach 97% > 95%")])
    with pytest.raises(RuntimeUnavailableError, match="97%"):
        _executeur(ordo, attente_s=60.0)._admettre_et_reserver("qwen3.8-27b-iq3s-mtp-64k")
    assert ordo.appels == 1


# ── Le routeur compte la place du modèle résident comme libre ──────────
# Même incident : après la description des images, le modèle vision restait
# résident ; le routeur voyait ~2 Gio libres et choisissait lfm2.5-2.6b pour
# toute la mission, alors que l'admission aurait arrêté llama-server.

from backend.runtime.execution_lease import vram_liberable_octets  # noqa: E402


def test_le_profil_resident_rend_son_empreinte_declaree() -> None:
    octets = vram_liberable_octets(lambda: ("qwen3.5-9b-vl-128k", 131072),
                                   {"qwen3.5-9b-vl-128k": 13.41})
    assert octets == int(13.41 * 1024 ** 3)


def test_rien_de_resident_rien_a_rendre() -> None:
    assert vram_liberable_octets(lambda: None, {"x": 1.0}) == 0


def test_un_profil_sans_empreinte_declaree_ne_rend_rien() -> None:
    assert vram_liberable_octets(lambda: ("inconnu", 4096), {}) == 0


def test_un_profil_illisible_ne_casse_pas_le_routage() -> None:
    def _casse():
        raise RuntimeError("gestionnaire absent")
    assert vram_liberable_octets(_casse, {}) == 0
