"""backend/core/keyword_matching.py — chantier Laya, 2026-09-27. Extracted
after the same substring-vs-word bug was found independently in
AdaptiveRouter._infer_task_type and TaskDecomposer._classify_task."""
from __future__ import annotations

from backend.core.keyword_matching import any_whole_word, count_whole_word


def test_fix_does_not_match_inside_prefix():
    assert not any_whole_word("update the config prefix", ["fix"])


def test_doc_does_not_match_inside_document():
    assert not any_whole_word("read the document", ["doc"])


def test_test_does_not_match_inside_latest_or_contest():
    assert not any_whole_word("install the latest release, enter the contest", ["test"])


def test_a_real_whole_word_still_matches():
    assert any_whole_word("please fix this bug", ["fix"])


def test_multi_word_keywords_still_match():
    assert any_whole_word("please clean up this module", ["clean up"])


def test_case_insensitive():
    assert any_whole_word("FIX THE BUG", ["fix"])


def test_count_whole_word_counts_only_real_matches():
    text = "fix the prefix and the suffix, then check the latest and the contest"
    assert count_whole_word(text, ["fix", "test", "check"]) == 2  # "fix" and "check"
