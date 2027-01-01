"""Evolution never reports as applied what it cannot apply (2026-09-26).

Found wiring the analysis button into /apercu: one POST /evolution/analyze
came back `{"action": "applied", "verdict": "allow"}`. `_apply_proposal`
changed nothing in the system — it set APPLIED, added the proposal's
*expected* gain to a running total and published `evolution.applied`.
Reports then showed "+20 %" and "Appliqué : …" in both interfaces for
improvements that never happened. No evolution type has a real applier:
a validated proposal is APPROVED, and a realized gain is None until one
is measured.
"""
from __future__ import annotations

from backend.evolution.evolution_engine import EvolutionEngine
from backend.evolution.evolution_models import EvolutionStatus, SystemMetrics


def _moteur_avec_une_proposition_validee() -> tuple[EvolutionEngine, list[dict]]:
    moteur = EvolutionEngine()
    resultats = moteur.run_full_pipeline(SystemMetrics(skill_success_rate=0.0))
    return moteur, resultats


def test_une_proposition_validee_est_approuvee_pas_appliquee():
    moteur, resultats = _moteur_avec_une_proposition_validee()
    assert resultats, "le scénario doit produire au moins une proposition"
    assert all(r["action"] != "applied" for r in resultats)
    assert moteur.get_proposals(EvolutionStatus.APPLIED) == []


def test_l_approbation_manuelle_n_applique_rien_non_plus():
    moteur, _ = _moteur_avec_une_proposition_validee()
    cible = moteur.get_proposals()[0]
    assert moteur.approve(cible.proposal_id)
    assert cible.status == EvolutionStatus.APPROVED


def test_aucun_gain_n_est_rapporte_sans_mesure():
    moteur, _ = _moteur_avec_une_proposition_validee()
    rapport = moteur.generate_report()
    assert rapport.total_gain_percent is None
    assert rapport.applied_changes == []
    assert moteur.stats()["total_gain_percent"] is None
