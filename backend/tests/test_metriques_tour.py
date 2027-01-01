"""Une sémantique de mesure pour les deux chemins du chat (2026-10-14).

Incidents empêchés : des fragments de flux comptés comme des jetons
(« 3 jetons à 6,9 tok/s ») ; un débit de génération calculé sur la durée
du tour outils compris (« 202 jetons en 911 s, 0,2 tok/s ») ; des prompts
successifs additionnés en « contexte occupé ».
"""
from backend.conversation.metriques_tour import (
    MetriquesTour, appel_depuis_usage, debit_generation_mesure, sortie_mesuree)


def test_usage_llamacpp_et_ollama_normalises():
    l = appel_depuis_usage({"prompt_tokens": 50, "completion_tokens": 20,
                            "timings": {"predicted_ms": 400.0, "prompt_ms": 30.0,
                                        "predicted_per_second": 50.0}})
    assert l == {"entree": 50, "sortie": 20, "generation_ms": 400.0, "prefill_ms": 30.0,
                 "generation_tok_s": 50.0, "source": "llamacpp"}
    o = appel_depuis_usage({"provider": "ollama", "prompt_eval_count": 10, "eval_count": 5,
                            "eval_duration": 250_000_000})
    assert o["sortie"] == 5 and o["generation_ms"] == 250.0 and o["source"] == "ollama"
    assert appel_depuis_usage({}) is None
    assert appel_depuis_usage({"timings": {}}) is None


def test_un_debit_partiel_ne_se_presente_pas_comme_celui_du_tour():
    complets = [{"sortie": 10, "generation_ms": 100.0}, {"sortie": 30, "generation_ms": 300.0}]
    assert debit_generation_mesure(complets) == 100.0
    assert debit_generation_mesure(complets + [{"sortie": 5}]) is None
    assert sortie_mesuree([]) is None
    assert sortie_mesuree(complets) == 40


def test_le_temps_d_outil_n_entre_pas_dans_le_debit_estime():
    m = MetriquesTour(debut=0.0)
    m.noter("content", {"text": "x" * 40}, t=1.0)
    m.noter("tool_calls", {"tool_calls": [{}]}, t=2.0)
    m.noter("tool_result", {"tool_calls": [{}]}, t=12.0)     # 10 s d'outil
    m.noter("content", {"text": "x" * 40}, t=13.0)
    m.fin = 13.0
    f = m.final()
    assert f["temps_outils_s"]["valeur"] == 10.0
    # 80 caractères = 20 jetons estimés sur 2 s de flux hors outils.
    assert f["debit_generation"] == {"valeur": 10.0, "nature": "estimee",
                                     "source": "caractères / 4 sur la durée du flux hors outils"}
    assert f["ttft_s"]["valeur"] == 1.0
    assert f["sortie"]["nature"] == "estimee"


def test_pendant_un_outil_le_debit_vif_est_indisponible_pas_zero():
    m = MetriquesTour(debut=0.0)
    m.noter("content", {"text": "abcd"}, t=1.0)
    m.noter("content", {"text": "abcd"}, t=1.6)
    assert m.debit_instantane(t=1.7)["nature"] == "estimee"
    m.noter("tool_calls", {"tool_calls": [{}]}, t=1.8)
    assert m.debit_instantane(t=1.9) == {"valeur": None, "nature": "indisponible"}


def test_l_occupation_est_celle_d_un_appel_et_le_pic_le_plus_grand():
    m = MetriquesTour(debut=0.0, fenetre=32768)
    m.ajouter_appel({"entree": 9000, "sortie": 200})
    m.ajouter_appel({"entree": 9400, "sortie": 100})
    m.ajouter_appel({"entree": 3000, "sortie": 50})            # après compaction
    f = m.final()
    assert f["contexte"]["valeur"] == 3050                      # le courant, pas 21 750
    assert f["contexte_pic"]["valeur"] == 9500
    assert f["entree"]["valeur"] == 3000
    assert f["entree_cumulee"]["valeur"] == 21400               # dite comme somme, à part


def test_sans_aucune_source_tout_est_indisponible():
    f = MetriquesTour(debut=0.0, fin=1.0).final()
    for cle in ("entree", "sortie", "ttft_s", "debit_generation", "debit_global", "contexte"):
        assert f[cle] == {"valeur": None, "nature": "indisponible"}, cle


def test_le_seuil_de_compaction_vient_du_code_de_l_agent():
    """La jauge alertait à 85 % quand l'agent avait déjà compacté à 75 %
    (147 456 sur 196 608, journal du 2026-10-08). Le seuil est demandé à
    l'agent installé ; sans lui, aucun chiffre n'est inventé."""
    from pathlib import Path

    import pytest

    from backend.conversation.compaction import seuil_agent

    if not (Path.home() / ".hermes/hermes-agent/venv/bin/python").exists():
        pytest.skip("Hermes Agent absent de cette machine")
    s = seuil_agent("ornith-1.5-9b-mtp-192k", 196608)
    assert s and s["jetons"] == 147456
    assert seuil_agent("", 196608) is None and seuil_agent("m", 0) is None


# ── La jauge pendant la réponse (2026-12-26) ────────────────────────────
#
# « Elle repart à zéro et se re-remplit, j'ai l'impression que ça arrive lors d'une relecture du contexte. » C'était vrai :
# un appel n'est compté qu'à sa fin, et rien ne tenait lieu de mesure avant.


def test_la_jauge_garde_la_reponse_precedente_puis_suit_l_appel_en_cours():
    m = MetriquesTour(debut=0.0, precedente=31000, fenetre_precedente=262144)
    assert m.instantane(1.0)["contexte"]["valeur"] == 31000
    assert m.instantane(1.0)["fenetre"] == 262144
    m.prompt_annonce = 32500
    assert m.contexte_courant()["valeur"] == 32500
    m.ajouter_appel({"entree": 32500, "sortie": 400})
    assert m.contexte_courant()["valeur"] == 32900
    m.prompt_annonce = 41000                                    # l'appel suivant, après un outil
    assert m.contexte_courant()["valeur"] == 41000


def test_un_appel_annexe_ne_fait_pas_plonger_la_jauge():
    m = MetriquesTour(debut=0.0)
    m.ajouter_appel({"entree": 32500, "sortie": 400})
    m.ajouter_appel({"entree": 300, "sortie": 12, "annexe": True})   # le titre de la conversation
    assert m.contexte_courant()["valeur"] == 32900


def test_un_tour_arrete_avant_la_fin_de_son_appel_garde_sa_mesure():
    m = MetriquesTour(debut=0.0, precedente=31000)
    m.prompt_annonce = 32500
    m.noter("content", {"text": "Je"}, 1.0)
    assert m.final()["contexte"]["valeur"] == 32500


def test_un_resume_ou_une_remise_a_zero_ne_ramenent_pas_l_ancien_chiffre():
    m = MetriquesTour(debut=0.0, precedente=200000)
    m.ajouter_appel({"nature": "compaction", "entree": 200000, "sortie": 900})
    assert m.contexte_courant()["valeur"] is None
    m = MetriquesTour(debut=0.0, precedente=200000)
    m.noter("content", {"text": "Conversation remise à zéro."}, 1.0)
    assert m.final()["contexte"]["valeur"] is None
