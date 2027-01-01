"""Whole-word keyword matching (chantier Laya, 2026-09-27).

`kw in text` is a substring test, not a word test: `"fix" in "prefix"`,
`"doc" in "document"`, `"test" in "latest"`/`"contest"`, and `"check" in
text` matches almost anything containing "check" as a fragment. Found
measuring `AdaptiveRouter._infer_task_type` and
`TaskDecomposer._classify_task`, which both classified real task
descriptions this way — the same class of defect
`backend/core/task_type_resolver.py` already avoids with its own
`(?<!\\w)...(?!\\w)` regex rules, extracted here so the fix is not
duplicated a third time.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable


@lru_cache(maxsize=256)
def _pattern(keyword: str) -> re.Pattern[str]:
    return re.compile(r"\b" + re.escape(keyword) + r"\b", re.IGNORECASE)


def any_whole_word(text: str, keywords: Iterable[str]) -> bool:
    """True if any of `keywords` appears in `text` as whole word(s), not
    merely as a substring fragment of a longer word."""
    return any(_pattern(kw).search(text) for kw in keywords)


def count_whole_word(text: str, keywords: Iterable[str]) -> int:
    """How many of `keywords` appear as whole words — for scorers that
    rank categories by keyword overlap rather than taking the first hit."""
    return sum(1 for kw in keywords if _pattern(kw).search(text))
