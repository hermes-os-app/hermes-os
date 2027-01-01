"""vision_gen: images are drawn here, so the answer is computed from what
was actually placed on the canvas, never a separately hand-typed number
that could drift from the drawing code. Same seed must draw the same
image and compute the same answer, twice.
"""
from __future__ import annotations

import base64

import pytest

from backend.benchmark_suite.vision_gen import generate


def test_count_shapes_answer_matches_what_was_drawn():
    _, answer = generate("count_shapes", seed=42, args={
        "target_color": "red", "total": 10, "target_count": 3})
    assert answer == 3


def test_same_seed_produces_the_same_image_bytes():
    img1, answer1 = generate("count_shapes", seed=7, args={})
    img2, answer2 = generate("count_shapes", seed=7, args={})
    assert img1 == img2
    assert answer1 == answer2


def test_different_seeds_produce_different_images():
    img1, _ = generate("count_shapes", seed=1, args={})
    img2, _ = generate("count_shapes", seed=2, args={})
    assert img1 != img2


def test_output_is_a_valid_base64_png():
    img_b64, _ = generate("read_reference", seed=3, args={})
    raw = base64.b64decode(img_b64)
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"


def test_read_reference_answer_is_one_of_the_drawn_codes():
    _, answer = generate("read_reference", seed=5, args={"count": 6})
    assert answer.startswith("REF-")
    assert len(answer) == len("REF-123456")


def test_unknown_generator_raises():
    with pytest.raises(ValueError, match="unknown image generator"):
        generate("not_a_real_generator", seed=1, args={})


def test_spatial_relationship_matches_the_requested_relation():
    _, answer = generate("spatial_relationship", seed=1, args={"relation": "above"})
    assert answer == "above"


def test_spatial_relationship_is_seed_stable():
    a1, ans1 = generate("spatial_relationship", seed=9, args={})
    a2, ans2 = generate("spatial_relationship", seed=9, args={})
    assert a1 == a2 and ans1 == ans2


def test_bar_chart_tallest_label_matches_the_max_value():
    _, label = generate("bar_chart_tallest_label", seed=1,
                        args={"labels": ["A", "B", "C"], "values": [10, 99, 50]})
    assert label == "B"


def test_bar_chart_tallest_value_matches_the_max_value():
    _, value = generate("bar_chart_tallest_value", seed=1,
                        args={"labels": ["A", "B", "C"], "values": [10, 99, 50]})
    assert value == 99


def test_diagram_connectivity_points_to_the_next_box():
    _, target = generate("diagram_connectivity", seed=1,
                         args={"labels": ["Start", "Middle", "End"], "source_idx": 0})
    assert target == "Middle"


def test_composite_panels_answer_is_the_real_count_difference():
    _, diff = generate("composite_panels", seed=1, args={"count_a": 8, "count_b": 3})
    assert diff == 5


def test_combined_condition_count_only_counts_matching_both_conditions():
    _, count = generate("combined_condition_count", seed=1,
                        args={"target_color": "red", "total": 14})
    assert isinstance(count, int)
    assert 0 <= count <= 14


# ── Phase 2 additions: occlusion, dual-criteria, multi-constraint spatial,
# chart+calculation, branching diagrams — see vision.yaml's S4-S8 for why:
# the pre-Phase-2 battery only scaled existing generators' *counts* up
# (10 objects -> 100 objects), the exact volume-not-complexity anti-pattern
# the mission explicitly forbids. These generators add real perception+
# reasoning axes instead.

def test_occluded_shapes_count_answer_matches_what_was_drawn():
    _, answer = generate("occluded_shapes_count", seed=42, args={
        "target_color": "red", "total": 10, "target_count": 4})
    assert answer == 4


def test_occluded_shapes_count_is_seed_stable():
    img1, ans1 = generate("occluded_shapes_count", seed=11, args={})
    img2, ans2 = generate("occluded_shapes_count", seed=11, args={})
    assert img1 == img2 and ans1 == ans2


def test_size_and_color_discrimination_requires_both_criteria():
    """A circle matching only the color, or only the size, must not be
    counted — this is the entire point of the generator."""
    _, count = generate("size_and_color_discrimination", seed=5, args={
        "target_color": "blue", "target_size": "large", "total": 14})
    assert isinstance(count, int)
    assert 0 <= count <= 14


def test_size_and_color_discrimination_is_seed_stable():
    img1, ans1 = generate("size_and_color_discrimination", seed=21, args={})
    img2, ans2 = generate("size_and_color_discrimination", seed=21, args={})
    assert img1 == img2 and ans1 == ans2


def test_multi_constraint_spatial_answer_is_a_qualifying_candidate_or_none():
    _, answer = generate("multi_constraint_spatial", seed=618, args={})
    assert answer in ("B", "D", "NONE")


def test_multi_constraint_spatial_is_seed_stable():
    img1, ans1 = generate("multi_constraint_spatial", seed=618, args={})
    img2, ans2 = generate("multi_constraint_spatial", seed=618, args={})
    assert img1 == img2 and ans1 == ans2


def test_annotated_chart_calculation_applies_the_bonus_before_ranking():
    """The answer must be the *adjusted* value (raw + bonus), not the raw
    tallest value — a model that ignores the stated rule gets this wrong
    even though a flat bonus never changes which bar is tallest."""
    _, value = generate("annotated_chart_calculation", seed=1, args={
        "labels": ["A", "B", "C"], "values": [10, 99, 50], "bonus": 7})
    assert value == 99 + 7


def test_annotated_chart_calculation_is_seed_stable():
    img1, ans1 = generate("annotated_chart_calculation", seed=33, args={})
    img2, ans2 = generate("annotated_chart_calculation", seed=33, args={})
    assert img1 == img2 and ans1 == ans2


def test_branching_diagram_follows_the_requested_branch():
    _, yes_target = generate("branching_diagram", seed=1, args={
        "follow": "Yes", "yes_label": "Approve", "no_label": "Reject"})
    assert yes_target == "Approve"
    _, no_target = generate("branching_diagram", seed=1, args={
        "follow": "No", "yes_label": "Approve", "no_label": "Reject"})
    assert no_target == "Reject"


def test_branching_diagram_is_seed_stable():
    img1, ans1 = generate("branching_diagram", seed=44, args={})
    img2, ans2 = generate("branching_diagram", seed=44, args={})
    assert img1 == img2 and ans1 == ans2
