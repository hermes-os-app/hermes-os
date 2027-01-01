"""`_valider_reasoning_budget` / `_valider_reasoning_effort`
(conversation/routes.py) — the backend stays authoritative on a forced
model's reasoning settings even though the Model Picker already filters
client-side.

Rewritten 2026-09-26 (a80ea41): a budget used to be valid only for a *role*
declaring a default `reasoning_budget_tokens`, so Ornith and LFM2.5 — which
reason — refused one. The source of truth is now the forced model's
`thinking_control` (config/models.yaml, checked against its GGUF template by
test_capacites_des_gabarits.py), for a role *or* a bare tag, bounded by the
window it is served at. And an effort level its template would reject never
reaches llama-server, which answered HTTP 500 to Qwen3.8-27B + "high".
"""
from __future__ import annotations

import pytest

from backend.conversation.chemin_du_tour import _valider_reasoning_budget, _valider_reasoning_effort

_CONFIG = {
    "roles": {
        "reasoning": {"model": "qwen3.8-27b-iq3s-64k", "num_ctx": 65536,
                      "reasoning_effort": "low", "reasoning_budget_tokens": 900},
        "standard": {"model": "ornith-1.5-9b-192k", "num_ctx": 196608},
        "vision": {"model": "qwen3-vl-4b-64k", "num_ctx": 77824},
    },
    "llamacpp": {
        "qwen3.8-27b-iq3s-64k": {"context_max": 65536, "thinking_control": "switch",
                           "reasoning_efforts": ["low", "medium", "xhigh"]},
        "ornith-1.5-9b-192k": {"context_max": 196608, "thinking_control": "switch"},
        "qwen3-vl-4b-64k": {"context_max": 77824, "thinking_control": "none"},
        "lfm2.5-2.6b-125k": {"context_max": 128000, "thinking_control": "model"},
    },
}


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    monkeypatch.setattr("backend.core.config.load_models_config", lambda: _CONFIG)


# ── budget ──────────────────────────────────────────────────────────────

def test_sans_modele_force_un_budget_n_est_jamais_valide():
    """L'auto-routage n'a pas de modèle fixe auquel rattacher un budget."""
    assert _valider_reasoning_budget(None, 900) is None


def test_sans_budget_rien_a_valider():
    assert _valider_reasoning_budget("reasoning", None) is None


def test_un_modele_qui_raisonne_accepte_un_budget_dans_sa_fenetre():
    assert _valider_reasoning_budget("reasoning", 1800) is None


def test_ornith_raisonne_et_accepte_un_budget_sans_en_declarer_par_defaut():
    """L'incident : `standard` n'a pas de budget par défaut, mais son modèle
    raisonne (interrupteur enable_thinking) — le budget était refusé."""
    assert _valider_reasoning_budget("standard", 4000) is None


def test_un_tag_sans_role_est_valide_contre_son_propre_catalogue():
    """Le Model Picker envoie un tag nu pour un modèle sans rôle."""
    assert _valider_reasoning_budget("lfm2.5-2.6b-125k", 2000) is None
    assert _valider_reasoning_budget("lfm2.5-2.6b-125k", 200_000) is not None


def test_un_modele_sans_canal_de_raisonnement_refuse_tout_budget():
    assert _valider_reasoning_budget("vision", 100) is not None


def test_un_budget_negatif_est_refuse():
    erreur = _valider_reasoning_budget("reasoning", -1)
    assert erreur is not None and "negative" in erreur


def test_un_budget_au_dela_de_la_fenetre_servie_est_refuse():
    erreur = _valider_reasoning_budget("reasoning", 70000)
    assert erreur is not None and "65536" in erreur


def test_un_budget_de_zero_est_distinct_d_un_budget_absent():
    """0 est une valeur légitime (« pas de budget de réflexion ») —
    jamais confondue avec l'absence de contrôle."""
    assert _valider_reasoning_budget("reasoning", 0) is None


# ── effort ──────────────────────────────────────────────────────────────

def test_un_niveau_accepte_par_le_gabarit_passe():
    assert _valider_reasoning_effort("reasoning", "xhigh") is None


def test_un_niveau_que_le_gabarit_rejetterait_est_refuse_avec_la_liste_reelle():
    erreur = _valider_reasoning_effort("reasoning", "high")
    assert erreur is not None and "xhigh" in erreur


def test_un_modele_sans_effort_reglable_refuse_un_niveau():
    assert _valider_reasoning_effort("standard", "low") is not None


def test_sans_effort_rien_a_valider():
    assert _valider_reasoning_effort("standard", None) is None
    assert _valider_reasoning_effort(None, "low") is None
