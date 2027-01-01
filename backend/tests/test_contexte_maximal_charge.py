"""Un modèle est chargé à la fenêtre maximale de son tag, jamais à une estimation de sa tâche.

Rejeu fact_5fc1b42e3c38 (2026-10-22) : Saluki, tag 128k, chargé à 65 536 parce que l'exigence de l'agent
valait le plancher. UI_REVIEW et UX_REVIEW ont débordé la fenêtre en 7 messages (« request (68013 tokens)
exceeds the available context size (65536 tokens) ») ; la compaction n'avait rien à résumer et les deux
tours sont partis sans verdict. Décision de l'opérateur : charger chaque modèle à son plafond.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def catalogue(monkeypatch, tmp_path):
    from backend.runtime import llamacpp_catalog, llamacpp_overrides

    (tmp_path / "x.gguf").write_bytes(b"")
    cat = {"grand-128k": {"gguf": "x.gguf", "gguf_dir": str(tmp_path), "context": 131072,
                          "context_max": 131072, "vram_gb": 13.8}}
    monkeypatch.setattr(llamacpp_catalog, "_catalog", lambda: cat)

    class _SansOverride:
        def get(self, _tag):
            return None

    monkeypatch.setattr(llamacpp_overrides, "get_override_store", lambda: _SansOverride())
    return cat


def test_le_chargement_ignore_la_fenetre_demandee_par_l_appelant(catalogue):
    from backend.runtime.llamacpp_catalog import resolve_profile

    for demande in (None, 4096, 32768, 65536, 999999):
        assert resolve_profile("grand-128k", demande).context == 131072, demande


def test_seul_un_banc_mesure_une_fenetre_precise(catalogue):
    from backend.runtime.llamacpp_catalog import resolve_profile

    assert resolve_profile("grand-128k", 32768, fenetre_de_banc=True).context == 32768
    assert resolve_profile("grand-128k", 999999, fenetre_de_banc=True).context == 131072


def test_l_indicateur_annonce_la_fenetre_chargee(catalogue, monkeypatch):
    from backend.conversation import harnais
    from backend.core import config

    monkeypatch.setattr(config, "load_models_config",
                        lambda: {"roles": {"petit": {"model": "grand-128k", "num_ctx": 32768}}})
    assert harnais.fenetre_de("grand-128k") == 131072


def test_l_admission_compte_le_modele_a_son_plafond(monkeypatch):
    """`resume_fond` déclarait 0,0 Gio pour lfm2.5-2.6b à 32 768 ; chargé à 128 000, il en coûte 5,8."""
    from backend.core import config
    from backend.runtime import execution_lease

    monkeypatch.setattr(config, "load_models_config", lambda: {
        "roles": {"resume_fond": {"model": "petit", "num_ctx": 32768, "vram_gb": 0.0},
                  "securite": {"model": "moyen", "num_ctx": 65536, "vram_gb": 9.0}},
        "llamacpp": {"petit": {"context": 128000, "vram_gb": 5.8},
                     "moyen": {"context": 131072, "vram_gb": 9.4}}})
    assert execution_lease.empreintes_par_tag() == {"petit": 5.8, "moyen": 9.4}
