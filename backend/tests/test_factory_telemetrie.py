"""La télémétrie de la Factory survit au redémarrage du backend (proposition 11 du 2026-11-11).

Banc du 2026-11-07 : la mesure de chaque appel vivait en mémoire dans le relais (256 par session) ; pour comprendre
pourquoi le spécifieur passait 575 s sur 60 s d'écriture, il a fallu croiser `state.db` et le registre de la Factory
par horodatage. Et une fin d'appel au plafond ne disait pas si le modèle réfléchissait ou écrivait.
"""
from __future__ import annotations

import json

from backend.factory import conduite, telemetrie


def _sse(*deltas: dict, fin: str = "length", usage: dict | None = None, timings: dict | None = None) -> str:
    lignes = [f"data: {json.dumps({'choices': [{'finish_reason': None, 'index': 0, 'delta': d}]})}" for d in deltas]
    lignes.append("data: " + json.dumps({"choices": [{"finish_reason": fin, "index": 0, "delta": {}}],
                                          "usage": usage or {}, "timings": timings or {}}))
    return "\n\n".join(lignes)


def test_une_fin_au_plafond_dit_si_le_modele_reflechissait_ou_ecrivait():
    assert telemetrie.lire_la_fin(_sse({"content": "début"}, {"reasoning_content": "/"})) == ("length", "reflexion")
    assert telemetrie.lire_la_fin(_sse({"reasoning_content": "plan"}, {"content": "# Spéc"})) == ("length", "texte")
    assert telemetrie.lire_la_fin(_sse({"tool_calls": [{"index": 0}]}, fin="tool_calls")) == ("tool_calls", "outil")


def test_un_appel_du_relais_est_consigne_sur_le_disque_et_se_lit_par_role_et_modele():
    from backend.runtime import relais_agent

    relais_agent.reset_pour_tests()
    cle = "travail:fact_abc123:SECURITY_REVIEW"
    conduite.annoncer(cle, "SECURITY_REVIEW")
    queue = _sse({"reasoning_content": "r"}, usage={"prompt_tokens": 9000, "completion_tokens": 6000,
                                                    "prompt_tokens_details": {"cached_tokens": 8000}},
                 timings={"cache_n": 8000, "prompt_ms": 2600.0, "predicted_ms": 150000.0,
                          "predicted_per_second": 40.0, "draft_n": 100, "draft_n_accepted": 70})
    relais_agent._compter(cle, queue.encode(), "", 155.0, "tiel", 1)
    relais_agent._compter("chat:x", queue.encode(), "", 1.0, "tiel")
    (a,) = telemetrie.appels(travail="fact_abc123")
    assert (a["role"], a["modele"], a["entree"], a["sortie"], a["cache"]) == ("SECURITY_REVIEW", "tiel", 9000, 6000, 8000)
    assert (a["fin"], a["derniere_sortie"], a["relances"], a["brouillon_accepte"]) == ("length", "reflexion", 1, 70)
    assert a["plafond_raisonnement"] and a["plafond_sortie"]
    (s,) = telemetrie.synthese()
    assert (s["appels"], s["satures_reflexion"], s["satures_ecriture"], s["debit_median"]) == (1, 1, 0, 40.0)
    assert len(telemetrie.appels()) == 1


def test_apres_un_redemarrage_le_delai_suit_le_debit_consigne():
    """La mémoire du relais est vide au démarrage : le débit consigné passe avant la valeur déclarée."""
    conduite._reinitialiser_pour_tests()
    for _ in range(conduite.ECHANTILLONS_MIN):
        telemetrie.noter("travail:fact_r:CODE_REVIEW", "lent", {"sortie": 900, "generation_tok_s": 11.0})
    assert conduite.debit("lent") == (11.0, "consigne")
    assert conduite.debit("inconnu")[1] in ("declare", "defaut")
