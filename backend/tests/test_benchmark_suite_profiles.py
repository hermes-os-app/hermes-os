"""profiles.py: the default (model, role) profiles, and that a role
tested under two models produces two independent profiles."""
from __future__ import annotations

from backend.benchmark_suite.profiles import (
    DEFAULT_PROFILES, custom_profile, profile_for, profiles_for_role,
)
from backend.benchmark_suite.schema import Role


def test_there_are_exactly_eleven_default_profiles():
    """Ten at Phase 3 (see CHANGELOG) + qwen3.8-27b-iq3s-64k's STANDARD profile
    (2026-09-26, measures the "sole model" routing switch's one real
    regression — test_standard_now_has_two_candidate_models) +
    qwen3.8-27b-q2kxl-128k's own STANDARD profile (2026-09-26, the lighter
    UD-Q2_K_XL quant, a real candidate for Ornith's role only if it
    measures competitively — see config/models.yaml's note on that tag).
    mimo26-9b-196k's own STANDARD profile (briefly 12, then 11) was
    removed the same day — MiMo itself was dropped from the catalog (GGUF
    deleted, not a production or long-term candidate), see CHANGELOG.
    qwen3.8-27b-q2kxl-128k's profile went the same way on 2026-09-28
    (GGUF deleted in the operator's cleanup, never held a role) — 11.
    2026-09-28, same day: three challengers from the IQ2_S/Qwen3.5 sweep —
    qwen3.8-27b-iq2s-mtp-128k (STANDARD), qwen3.5-9b-vl-128k and
    qwen3.8-27b-iq2s-vl-64k (VISION) — 14. Then the IQ3_S's MTP variant,
    which took its five roles, under ORCHESTRATOR/CODE/REASONING — 17.
    Then the operator's second cleanup (2026-09-28) removed the files of
    the plain IQ3_S (4 profiles, its MTP variant keeps the three reasoning
    ones), qwen3-vl-4b-64k and the 27B's vision mmproj — 11."""
    assert len(DEFAULT_PROFILES) == 11


def test_orchestrator_code_reasoning_each_have_two_models():
    """gpt-oss-20b and the IQ3_S's MTP variant. The plain IQ3_S left with
    its GGUF on 2026-09-28; its runs stay in the store for comparison."""
    for role in (Role.ORCHESTRATOR, Role.CODE, Role.REASONING):
        assert {p.model for p in profiles_for_role(role)} == {
            "gpt-oss-20b-128k", "qwen3.8-27b-iq3s-mtp-64k"}


def test_micro_turbo_have_exactly_one_model():
    for role in (Role.MICRO, Role.TURBO):
        assert len(profiles_for_role(role)) == 1


def test_vision_keeps_only_the_role_holder():
    """2026-09-28: Qwen3.5-9B won the vision comparison (75 %) against
    qwen3-vl-4b-64k (65.6 %) and the 27B with its BF16 mmproj (71.9 %);
    both losers left with their files."""
    models = {p.model for p in profiles_for_role(Role.VISION)}
    assert models == {"qwen3.5-9b-vl-128k"}


def test_standard_now_has_two_candidate_models():
    """Ornith (incumbent), qwen3.8-27b-iq3s-64k (measured regression — 65536
    context can't hold STANDARD's long-context battery, calibrated for
    Ornith's own (now corrected, 2026-09-26) 196608: global=75.0,
    reliability=78.1%, 7/32 timeouts — kept off STANDARD's production role
    for exactly this reason, see config/models.yaml), and
    qwen3.8-27b-q2kxl-128k (2026-09-26, lighter quant — measured Full
    global=68.8/reliability=75.0, loses to both Ornith and the IQ3_S
    qwen3.8-27b-iq3s-64k above on quality, reliability, and speed; kept as a
    documented candidate, not a production contender — see
    config/models.yaml's note on that tag). mimo26-9b-196k was
    dropped (see CHANGELOG, 2026-09-26) — not a production or long-term
    candidate, its GGUF removed from disk. qwen3.8-27b-q2kxl-128k likewise
    on 2026-09-28 (operator's cleanup, GGUF deleted). Same day,
    qwen3.8-27b-iq2s-mtp-128k joins: the 27B at the 128k STANDARD's
    long-context battery needs, which the IQ3_S's 65536 could not hold.
    The IQ3_S itself left with its GGUF in the second cleanup."""
    models = {p.model for p in profiles_for_role(Role.STANDARD)}
    assert models == {"ornith-1.5-9b-mtp-192k", "qwen3.8-27b-iq2s-mtp-128k"}


def test_same_model_under_two_roles_are_separate_profiles():
    orchestrator = profile_for(Role.ORCHESTRATOR, "gpt-oss-20b-128k")
    code = profile_for(Role.CODE, "gpt-oss-20b-128k")
    assert orchestrator is not None and code is not None
    assert orchestrator is not code
    assert orchestrator.role != code.role


def test_thinking_roles_default_think_true():
    for role in (Role.ORCHESTRATOR, Role.CODE, Role.REASONING):
        for profile in profiles_for_role(role):
            assert profile.think is True


def test_non_thinking_roles_default_think_false():
    for role in (Role.MICRO, Role.TURBO, Role.STANDARD, Role.VISION):
        for profile in profiles_for_role(role):
            assert profile.think is False


def test_custom_profile_overrides_are_honoured():
    profile = custom_profile(Role.STANDARD, "some-other-tag", num_ctx=16384,
                             max_tokens=512, think=True)
    assert profile.num_ctx == 16384
    assert profile.max_tokens == 512
    assert profile.think is True


def test_every_profile_has_a_positive_num_ctx():
    for profile in DEFAULT_PROFILES:
        assert profile.num_ctx > 0


def test_qwen38_code_has_an_explicit_reasoning_budget():
    """Phase 3 fix: without this, Qwen3.8's chat template defaults
    think=True to 'xhigh' and llama-server's own reasoning_budget default
    is -1/unrestricted — reasoning was free to consume the whole
    max_tokens ceiling with zero tokens left for content (measured
    2026-09-26: 5/7 CODE tasks hit finish_reason=length with 0 content
    chars). This profile is the only place that fix belongs. Carried to
    the MTP variant with the roles (2026-09-28)."""
    profile = profile_for(Role.CODE, "qwen3.8-27b-iq3s-mtp-64k")
    assert profile is not None
    assert profile.reasoning_effort == "medium"
    assert profile.reasoning_budget_tokens == 1800
    # max_tokens stays the separate, pre-existing output ceiling — the
    # reasoning budget is a sub-cap within it, not a replacement for it.
    assert profile.max_tokens == 4096


def test_qwen38_orchestrator_and_reasoning_each_have_their_own_reasoning_budget():
    """2026-09-26: ORCHESTRATOR and REASONING under qwen3.8-27b-iq3s-64k received
    their own fix, superseding the Phase 3 contract (this test replaces
    test_qwen38_reasoning_budget_is_not_shared_across_roles, which asserted
    both stayed on the server's own defaults — that was true only because
    neither had been swept yet). Each is still its own InferenceProfile
    (profiles.py's whole design point) — same value here (low/900) because
    the sweep found no real per-role optimum, not because the fields are
    shared. See profiles.py's own comments for the measured sweep."""
    for role in (Role.ORCHESTRATOR, Role.REASONING):
        profile = profile_for(role, "qwen3.8-27b-iq3s-mtp-64k")
        assert profile is not None
        assert profile.reasoning_effort == "low"
        assert profile.reasoning_budget_tokens == 900
        assert profile.max_tokens == 2048


def test_default_profiles_still_use_greedy_decoding():
    """Non-regression for the 2026-09-26 temperature/top_p wiring fix: it
    must not silently change any default profile's decoding, past or
    present count."""
    for profile in DEFAULT_PROFILES:
        assert profile.temperature == 0.0
        assert profile.top_p is None


def test_custom_profile_honours_temperature_and_top_p_overrides():
    profile = custom_profile(Role.STANDARD, "bonsai2-27b", num_ctx=131072,
                             temperature=1.0, top_p=0.95)
    assert profile.temperature == 1.0
    assert profile.top_p == 0.95


def test_gpt_oss_code_reasoning_budget_untouched():
    """The other CODE profile (gpt-oss-20b-128k) never showed this failure
    mode and is out of scope for this fix."""
    profile = profile_for(Role.CODE, "gpt-oss-20b-128k")
    assert profile is not None
    assert profile.reasoning_effort is None
    assert profile.reasoning_budget_tokens is None


# 2026-09-28 : le formulaire de lancement n'offrait que les modèles déjà
# attribués (DEFAULT_PROFILES) — un modèle ajouté au catalogue ne pouvait
# être testé qu'en tapant son tag à la main. La flotte vient désormais du
# catalogue llama.cpp, spécialistes (embedding, reranker, OCR) exclus.
def _fleet_with(monkeypatch, tmp_path, config):
    from backend.benchmark_suite import profiles
    from backend.core import config as core_config

    for name in ("gen.gguf", "rr.gguf", "ocr.gguf", "new.gguf", "vl.gguf"):
        (tmp_path / name).write_bytes(b"x")

    class _S:
        llamacpp_gguf_dir = str(tmp_path)

    monkeypatch.setattr(core_config, "load_models_config", lambda: config)
    monkeypatch.setattr(core_config, "get_settings", lambda: _S())
    return {m["model"]: m for m in profiles.fleet_models()}


def test_fleet_offers_unassigned_models_and_drops_specialists(monkeypatch, tmp_path):
    fleet = _fleet_with(monkeypatch, tmp_path, {
        "roles": {"standard": {"model": "gen"}, "reranker": {"model": "rr"},
                  "ocr": {"model": "ocr"}, "vision": {"model": "vl"}},
        "llamacpp": {
            "gen": {"gguf": "gen.gguf", "context": 65536},
            "rr": {"gguf": "rr.gguf", "context": 4096, "extra_args": ["--reranking"]},
            "ocr": {"gguf": "ocr.gguf", "context": 8192, "mmproj": "m.gguf"},
            "new": {"gguf": "new.gguf", "context": 131072},
            "vl": {"gguf": "vl.gguf", "context": 65536, "mmproj": "m.gguf"},
            "absent": {"gguf": "absent.gguf", "context": 65536},
            "off": {"available": False, "reason": "not downloaded"},
        },
    })
    assert set(fleet) == {"gen", "new", "vl"}
    assert fleet["new"]["roles"] == [] and fleet["new"]["num_ctx"] == 131072
    assert fleet["vl"]["vision"] is True and fleet["gen"]["vision"] is False


def test_a_specialist_that_also_serves_a_generalist_role_stays(monkeypatch, tmp_path):
    fleet = _fleet_with(monkeypatch, tmp_path, {
        "roles": {"ocr": {"model": "vl"}, "vision": {"model": "vl"}},
        "llamacpp": {"vl": {"gguf": "vl.gguf", "context": 65536, "mmproj": "m.gguf"}},
    })
    assert set(fleet) == {"vl"}
