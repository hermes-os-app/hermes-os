"""Deterministic context budgeting for Hermes OS.

PR #7 starts from a narrow, real boundary: the mission relay already crosses
model/process boundaries and is inserted into execution prompts. This module
makes the relay's contribution budgeted and explainable instead of letting
large upstream payloads grow without a contract.

This is intentionally not a tokenizer, summarizer, or model-specific context
manager. A first safe increment needs deterministic behavior that works with
plain text and survives a model/provider swap. Token counts are therefore a
conservative estimate (about four characters per token) and are explicitly
identified as estimates.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from typing import Iterable


CHARS_PER_TOKEN_ESTIMATE = 4


class ContextBudgetError(ValueError):
    """The mandatory context alone cannot fit in the declared budget."""


@dataclass(frozen=True)
class ContextBudget:
    """A bounded context allocation expressed in estimated tokens."""

    max_tokens: int

    def __post_init__(self) -> None:
        if self.max_tokens < 1:
            raise ValueError("context budget must be positive")

    def estimate(self, text: str) -> int:
        return estimate_tokens(text)


@dataclass(frozen=True)
class ContextSegment:
    """One independently droppable piece of context.

    Higher priority segments survive before lower priority ones. Mandatory
    segments are never silently dropped; when they do not fit, assembly fails
    closed so the caller cannot mistake an incomplete contract for a complete
    prompt.
    """

    name: str
    text: str
    priority: int
    mandatory: bool = False
    order: int = 0


@dataclass(frozen=True)
class ContextAssembly:
    """Result of a deterministic context assembly pass."""

    text: str
    used_tokens: int
    budget_tokens: int
    included: tuple[str, ...]
    omitted: tuple[str, ...]

    @property
    def degraded(self) -> bool:
        return bool(self.omitted)


def estimate_tokens(text: str) -> int:
    """Estimate token usage without pretending it is provider telemetry."""
    if not text:
        return 0
    return max(1, ceil(len(text) / CHARS_PER_TOKEN_ESTIMATE))


def assemble_context(
    segments: Iterable[ContextSegment],
    budget: ContextBudget,
) -> ContextAssembly:
    """Select the highest-value complete segments that fit the budget.

    The algorithm is deliberately simple and reproducible:

    1. empty segments are ignored;
    2. mandatory segments are reserved first;
    3. optional segments are considered by descending priority, preserving
       source order for ties;
    4. a segment is either included in full or omitted in full.

    We do not truncate arbitrary text in the middle because a cut contract,
    file path, command, or verification finding can become more dangerous
    than omitting the whole optional block.
    """
    source = [
        segment
        for segment in segments
        if segment.text and segment.text.strip()
    ]

    mandatory = [segment for segment in source if segment.mandatory]
    optional = [segment for segment in source if not segment.mandatory]

    mandatory = sorted(mandatory, key=lambda item: item.order)
    optional = sorted(
        optional,
        key=lambda item: (-item.priority, item.order),
    )

    included: list[ContextSegment] = []
    used = 0
    mandatory_names: set[str] = set()
    for segment in mandatory:
        cost = estimate_tokens(segment.text)
        if used + cost > budget.max_tokens:
            raise ContextBudgetError(
                "mandatory context exceeds the declared budget: "
                f"{segment.name!r} needs about {cost} tokens with "
                f"{budget.max_tokens - used} tokens remaining"
            )
        included.append(segment)
        mandatory_names.add(segment.name)
        used += cost

    omitted: list[str] = []
    for segment in optional:
        cost = estimate_tokens(segment.text)
        if used + cost <= budget.max_tokens:
            included.append(segment)
            used += cost
        else:
            omitted.append(segment.name)

    included.sort(key=lambda item: item.order)
    text = "\n\n".join(segment.text.strip() for segment in included)
    included_names = tuple(segment.name for segment in included)
    omitted_names = tuple(
        segment.name for segment in source
        if segment.name not in mandatory_names and segment.name in omitted
    )
    return ContextAssembly(
        text=text,
        used_tokens=used,
        budget_tokens=budget.max_tokens,
        included=included_names,
        omitted=omitted_names,
    )


__all__ = [
    "CHARS_PER_TOKEN_ESTIMATE",
    "ContextAssembly",
    "ContextBudget",
    "ContextBudgetError",
    "ContextSegment",
    "assemble_context",
    "estimate_tokens",
]
