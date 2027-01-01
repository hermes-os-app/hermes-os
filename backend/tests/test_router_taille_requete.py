"""Routage selon la taille de la requête (2026-09-28).

L'incident qu'il empêche : `writing`, `summary_long` et `research` placent
le 27B IQ2_S (fenêtre 131072) avant Ornith (196608). Un document de 150k
jetons partait vers le modèle qui ne pouvait pas le lire, et la table de
routage n'avait aucun moyen de le savoir.
"""
from __future__ import annotations

from backend.core.router import (
    CARACTERES_PAR_JETON, RESERVE_REPONSE, ModelRouter, contexte_requis,
)

#: Configuration synthétique : la règle ne doit pas dépendre des fenêtres
#: du catalogue du jour (voir POLITIQUE_VRAM dans test_router.py).
CONFIG = {
    "roles": {
        "petit": {"model": "petit-128k", "tier": "quality", "num_ctx": 131072, "vram_gb": 14},
        "grand": {"model": "grand-192k", "tier": "standard", "num_ctx": 196608, "vram_gb": 14},
    },
    "routing": {"writing": ["petit", "grand"]},
}


def test_requete_courte_garde_l_ordre_de_la_table():
    decision = ModelRouter(CONFIG).select_model("writing", required_ctx=20_000)
    assert decision.role == "petit"
    assert "request needs" not in decision.reason


def test_requete_plus_grande_que_la_premiere_fenetre_passe_au_suivant():
    decision = ModelRouter(CONFIG).select_model("writing", required_ctx=150_000)
    assert decision.role == "grand"
    assert "smaller windows skipped" in decision.reason


def test_modele_charge_trop_petit_n_est_pas_reutilise():
    """La réutilisation d'un modèle chargé passe après la fenêtre : garder
    le 128k en VRAM pour un document de 150k économise un rechargement et
    perd le document."""
    decision = ModelRouter(CONFIG).select_model(
        "writing", loaded_models=["petit-128k"], required_ctx=150_000)
    assert decision.role == "grand"


def test_requete_plus_grande_que_tout_garde_la_plus_grande_fenetre():
    decision = ModelRouter(CONFIG).select_model("writing", required_ctx=500_000)
    assert decision.role == "grand"
    assert "largest kept" in decision.reason


def test_sans_taille_le_routage_est_inchange():
    assert ModelRouter(CONFIG).select_model("writing").role == "petit"


def test_candidats_disent_pourquoi_la_fenetre_ecarte():
    candidats = ModelRouter(CONFIG).candidats("writing", "grand", required_ctx=150_000)
    petit = next(c for c in candidats if c["role"] == "petit")
    assert "fenêtre trop petite" in petit["raison"]


def test_contexte_requis_compte_le_texte_et_la_reserve():
    messages = [{"role": "user", "content": "x" * 30_000}, {"role": "system", "content": None}]
    assert contexte_requis(messages) == int(30_000 / CARACTERES_PAR_JETON) + RESERVE_REPONSE
    assert contexte_requis([]) == 0


def test_production_document_long_en_redaction_va_a_la_plus_grande_fenetre(models_config):
    """Sur le vrai catalogue : 450 000 caractères (~150k jetons) en
    rédaction ne partent pas vers une fenêtre de 128k."""
    router = ModelRouter(models_config)
    requis = contexte_requis([{"role": "user", "content": "mot " * 112_500}])
    decision = router.select_model("writing", required_ctx=requis)
    fenetre = int(models_config["roles"][decision.role]["num_ctx"])
    assert fenetre >= requis
