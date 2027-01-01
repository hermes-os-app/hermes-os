"""Evolution Simulator for Hermes OS (HOS-058) — projection, pas preuve.

## Ce que ce module faisait

`simulate()` multipliait les métriques par le gain attendu de la proposition
et un bruit `random.uniform(-0.1, 0.1)`, puis concluait « improvement » —
ce qui était donc vrai par construction : une proposition qui annonce +20 %
« simulait » +20 % ± 10 %. Sans métriques, il inventait les siennes
(`latency_ms=500, success_rate=0.75`). Le résultat était présenté comme une
expérience.

## Ce qu'il fait

Une **projection déterministe**, marquée `ESTIMATE_ONLY`, des métriques
fournies — et rien quand rien n'est fourni. Elle sert à montrer à
l'opérateur ce que la proposition *prétend*, jamais à établir qu'elle
améliore quoi que ce soit : `EvolutionExperiment.is_evidence` vaut `False`,
et le journal d'évolution refuse de passer une proposition en VERIFIED
sur cette base.

La seule simulation qui vaut preuve est celle d'une proposition qui a un
applicateur réel — aujourd'hui, la politique de score — et elle ne se fait
pas ici : elle **rejoue** les décisions journalisées sous les nouveaux poids
(`evolution/intelligence_evolution.py`). Le moteur de simulation runtime
(`runtime/simulation/`) n'est pas utilisé : il prédit le choix d'un runtime
d'après des scores de runtime, il ne sait rien d'une politique de score de
modèle ni d'une proposition d'agent ou de skill.
"""

from __future__ import annotations

import itertools
import time
from typing import Any

from .evolution_models import (
    EvolutionExperiment,
    EvolutionProposal,
    EvolutionType,
)

_compteur = itertools.count(1)


class EvolutionSimulator:
    """Projection déterministe des métriques qu'une proposition annonce."""

    def __init__(self) -> None:
        self._experiments: list[EvolutionExperiment] = []

    def simulate(self, proposal: EvolutionProposal,
                 current_metrics: dict[str, float] | None = None) -> EvolutionExperiment:
        before = {k: float(v) for k, v in (current_metrics or {}).items() if v is not None}
        if before:
            after = self._projeter(proposal, before)
            result = self._evaluate_result(before, after)
            conclusion = (
                f"Projection ESTIMATE_ONLY de {proposal.proposal_id} : ce que la proposition "
                f"annonce (+{proposal.expected_gain:.0f} % × confiance {proposal.confidence:.0%}), "
                "appliqué aux métriques fournies. Ce n'est pas une mesure.")
        else:
            after = {}
            result = "no_change"
            conclusion = (f"Aucune métrique mesurée pour {proposal.proposal_id} : "
                          "rien à projeter, rien de prouvé.")
        experiment = EvolutionExperiment(
            experiment_id=f"exp_{int(time.time())}_{next(_compteur)}",
            proposal_id=proposal.proposal_id,
            before_metrics=before,
            after_metrics=after,
            result=result,
            conclusion=conclusion,
            basis="ESTIMATE_ONLY",
        )
        self._experiments.append(experiment)
        return experiment

    def _projeter(self, proposal: EvolutionProposal, before: dict[str, float]) -> dict[str, float]:
        facteur = proposal.expected_gain / 100.0 * proposal.confidence
        after = dict(before)
        t = proposal.evolution_type
        if t in (EvolutionType.RUNTIME_OPTIMIZATION, EvolutionType.MODEL_SWITCH,
                 EvolutionType.WORKFLOW_OPTIMIZATION):
            if "latency_ms" in before:
                after["latency_ms"] = max(10.0, before["latency_ms"] * (1.0 - facteur))
        if t in (EvolutionType.SKILL_IMPROVEMENT, EvolutionType.AGENT_IMPROVEMENT,
                 EvolutionType.MODEL_SWITCH, EvolutionType.RUNTIME_OPTIMIZATION):
            if "success_rate" in before:
                after["success_rate"] = min(1.0, before["success_rate"] * (1.0 + facteur))
        if t == EvolutionType.MEMORY_OPTIMIZATION and "hit_rate" in before:
            after["hit_rate"] = min(1.0, before["hit_rate"] * (1.0 + facteur))
        return after

    def _evaluate_result(self, before: dict[str, float], after: dict[str, float]) -> str:
        improvements = regressions = 0
        for key, avant in before.items():
            apres = after.get(key, avant)
            plus_bas_mieux = key in ("latency_ms", "cost")
            if apres == avant:
                continue
            if (apres < avant) == plus_bas_mieux:
                improvements += 1
            else:
                regressions += 1
        if improvements > regressions:
            return "improvement"
        if regressions > improvements:
            return "regression"
        return "no_change"

    def get_experiments(self, proposal_id: str | None = None) -> list[EvolutionExperiment]:
        if proposal_id:
            return [e for e in self._experiments if e.proposal_id == proposal_id]
        return list(self._experiments)

    def stats(self) -> dict[str, Any]:
        experiments = self._experiments
        return {
            "total_experiments": len(experiments),
            "basis": "ESTIMATE_ONLY",
            "projected_improvements": sum(1 for e in experiments if e.result == "improvement"),
            "projected_regressions": sum(1 for e in experiments if e.result == "regression"),
            "no_changes": sum(1 for e in experiments if e.result == "no_change"),
        }
