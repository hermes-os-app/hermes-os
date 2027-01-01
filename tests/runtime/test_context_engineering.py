from __future__ import annotations

import pytest

from backend.mission.relais import Phase, Relais
from backend.runtime.context_engineering import (
    ContextBudget,
    ContextBudgetError,
    ContextSegment,
    assemble_context,
    estimate_tokens,
)
from backend.runtime.context_policy import profile_for_role


def test_assemble_context_keeps_mandatory_and_prefers_high_priority() -> None:
    result = assemble_context(
        [
            ContextSegment("objective", "A" * 20, 100, mandatory=True, order=0),
            ContextSegment("low", "B" * 40, 10, order=1),
            ContextSegment("high", "C" * 40, 90, order=2),
        ],
        ContextBudget(16),
    )

    assert result.included == ("objective", "high")
    assert result.omitted == ("low",)
    assert result.degraded is True


def test_assemble_context_follows_source_order_after_priority_selection() -> None:
    result = assemble_context(
        [
            ContextSegment("low", "low", 10, order=0),
            ContextSegment("high", "high", 20, order=1),
            ContextSegment("medium", "medium", 15, order=2),
        ],
        ContextBudget(10),
    )

    assert result.included == ("low", "high", "medium")
    assert result.text == "low\n\nhigh\n\nmedium"


def test_mandatory_overflow_fails_closed() -> None:
    with pytest.raises(ContextBudgetError):
        assemble_context(
            [ContextSegment("contract", "C" * 100, 100, mandatory=True)],
            ContextBudget(5),
        )


def test_estimate_is_explicitly_bounded_and_does_not_claim_provider_counts() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("1234") == 1
    assert estimate_tokens("12345") == 2


def test_relay_role_profiles_are_explicit() -> None:
    assert profile_for_role("reasoning").name == "deep-agent"
    assert profile_for_role("code").name == "code"
    assert profile_for_role("double_check").name == "deep-agent"
    assert profile_for_role("unknown").name == "interactive"


def test_relay_execution_uses_the_code_profile_budget() -> None:
    relay = Relais(
        objectif="Construire un résultat vérifiable",
        amont="résultat amont " * 4000,
        decisions=["decision " * 100],
        memoire=["memoire " * 100],
    )

    contexte = relay.pour(Phase.EXECUTION)

    assert "Objectif de la mission" in contexte
    assert estimate_tokens(contexte) <= int(16384 * 0.35)


def test_relay_can_use_an_explicit_budget() -> None:
    relay = Relais(
        objectif="Objectif",
        amont="A" * 1000,
        decisions=["D" * 1000],
    )

    contexte = relay.pour(Phase.EXECUTION, max_tokens=20)

    assert "Objectif de la mission" in contexte
    assert "Déjà fait" not in contexte
    assert "Décisions déjà prises" not in contexte
