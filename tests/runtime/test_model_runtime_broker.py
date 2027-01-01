from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.core.router import ModelRouter
from backend.runtime.model_runtime_broker import ModelAdmissionError, ModelLease, ModelRuntimeBroker


@pytest.fixture()
def broker() -> ModelRuntimeBroker:
    return ModelRuntimeBroker(
        router=ModelRouter(
            {
                "roles": {
                    "standard": {"model": "general", "tier": "standard", "num_ctx": 262144},
                    "code": {"model": "coder", "tier": "quality", "num_ctx": 65536},
                },
                "routing": {
                    "conversation": ["standard"],
                    "code_generation": ["code"],
                },
                "thinking": {"default": False, "by_task_type": {"code_generation": True}},
            }
        ),
        ollama_url="http://127.0.0.1:9",
    )


def test_plan_serves_the_roles_window_for_conversation(broker: ModelRuntimeBroker) -> None:
    """Was `test_plan_bounds_conversation_context` (8192): the per-task cap
    was removed on 2026-09-26 (user decision, d16d163) — the role's own
    window is served, the profile name is kept as information only."""
    lease = broker.plan("conversation", request_source="test")
    assert lease.decision.model == "general"
    assert lease.decision.num_ctx == 262144
    assert lease.decision.context_profile == "interactive"


def test_plan_serves_the_roles_window_for_code(broker: ModelRuntimeBroker) -> None:
    lease = broker.plan("code_generation", request_source="test")
    assert lease.decision.model == "coder"
    assert lease.decision.num_ctx == 65536
    assert lease.decision.thinking is True


def test_requested_context_can_only_shrink_the_window(broker: ModelRuntimeBroker) -> None:
    """An explicit request still never grows past the model's measured
    window; below it, it is honoured as asked."""
    assert broker.plan("conversation", requested_context=10_000_000).decision.num_ctx == 262144
    assert broker.plan("conversation", requested_context=16384).decision.num_ctx == 16384


def test_from_decision_does_not_reselect(broker: ModelRuntimeBroker) -> None:
    decision = broker.plan("code_generation").decision
    wrapped = broker.from_decision(decision, request_source="adaptive-router")
    assert wrapped.decision == decision
    assert wrapped.request_source == "adaptive-router"


class FakeResourceManager:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.released: list[str] = []

    def reserve_resources(self, bytes_requested: int, runtime_id: str, resource_type, model_name=None, priority=0):
        del bytes_requested, runtime_id, resource_type, model_name, priority
        if not self.allowed:
            return SimpleNamespace(success=False, allocation=None, reason="insufficient VRAM")
        return SimpleNamespace(
            success=True,
            allocation=SimpleNamespace(allocation_id="alloc-1"),
        )

    def release_resources(self, allocation_id: str):
        self.released.append(allocation_id)
        return 1024


def test_acquire_records_physical_reservation() -> None:
    manager = FakeResourceManager()
    broker = ModelRuntimeBroker(resource_manager=manager, footprint_for=lambda _: 1024)
    lease = broker.plan("conversation", request_source="test", available_vram_gb=16)

    admitted = broker.acquire(lease)
    assert admitted.admitted is True
    assert admitted.allocation_id == "alloc-1"
    assert admitted.resource_bytes == 1024

    released = broker.release(admitted)
    assert released.admitted is False
    assert manager.released == ["alloc-1"]


def test_acquire_fails_closed_on_denial() -> None:
    manager = FakeResourceManager(allowed=False)
    broker = ModelRuntimeBroker(resource_manager=manager, footprint_for=lambda _: 1024)
    lease = broker.plan("conversation")

    with pytest.raises(ModelAdmissionError, match="insufficient VRAM"):
        broker.acquire(lease)


def test_acquire_requires_a_vram_footprint(broker: ModelRuntimeBroker) -> None:
    manager = FakeResourceManager()
    broker_with_manager = ModelRuntimeBroker(router=ModelRouter({
        "roles": {"standard": {"model": "general", "tier": "standard", "num_ctx": 8192}},
        "routing": {"conversation": ["standard"]},
        "thinking": {"default": False},
    }), resource_manager=manager)
    lease = broker_with_manager.plan("conversation")

    with pytest.raises(ModelAdmissionError, match="No positive VRAM footprint"):
        broker_with_manager.acquire(lease)


def test_acquire_requires_resource_manager(broker: ModelRuntimeBroker) -> None:
    lease = broker.plan("conversation")
    with pytest.raises(ModelAdmissionError, match="requires ResourceManager"):
        broker.acquire(lease, resource_bytes=1024)


def test_lease_serialises_runtime_state(broker: ModelRuntimeBroker) -> None:
    lease = broker.plan("conversation", request_source="test")
    payload = lease.to_dict()
    assert payload["request_source"] == "test"
    assert payload["runtime_id"] == "ollama"
    assert payload["admitted"] is False
    assert ModelLease is type(lease)


def test_parallelism_defaults_to_one(monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker) -> None:
    monkeypatch.delenv("OLLAMA_NUM_PARALLEL", raising=False)
    assert broker._int_env("OLLAMA_NUM_PARALLEL") == 1


def test_invalid_parallelism_is_conservative(monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker) -> None:
    monkeypatch.setenv("OLLAMA_NUM_PARALLEL", "nope")
    assert broker._int_env("OLLAMA_NUM_PARALLEL") == 1


# ── 2026-09-26 llama.cpp chantier §3 : ModelLease's extended runtime
# configuration fields ──────────────────────────────────────────────────

def test_plan_resolves_runtime_id_instead_of_defaulting_to_ollama(
    monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker,
) -> None:
    """A model llama.cpp actually catalogues must not be mislabelled
    "ollama" just because that used to be the hardcoded default (the
    exact defect fixed the same day on the mission path, see
    `RealTaskExecutor._backend_id_for`)."""
    monkeypatch.setattr(
        "backend.connectors.inference_client.resolved_backend_for",
        lambda settings, model: "llamacpp",
    )
    lease = broker.plan("conversation", request_source="test")
    assert lease.runtime_id == "llamacpp"


def test_plan_leaves_llamacpp_fields_none_for_ollama_lease(broker: ModelRuntimeBroker) -> None:
    """No catalog entry resolved (the fixture's fake roles aren't in
    config/models.yaml's real llamacpp: catalog) → Ollama-served, and
    every llama.cpp-specific field stays None, never a fabricated
    default."""
    lease = broker.plan("conversation", request_source="test")
    assert lease.runtime_id == "ollama"
    assert (lease.ctk, lease.ctv, lease.device, lease.flash_attn,
            lease.gpu_layers, lease.slots) == (None, None, None, None, None, None)


def test_plan_enriches_llamacpp_lease_with_kv_and_device(
    monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker,
) -> None:
    from backend.runtime.llamacpp_catalog import LlamaCppProfile

    monkeypatch.setattr(
        "backend.connectors.inference_client.resolved_backend_for",
        lambda settings, model: "llamacpp",
    )
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile",
        lambda tag, num_ctx: LlamaCppProfile(
            tag=tag, model_path="/fake.gguf", ctk="q4_0", ctv="f16",
            context=num_ctx or 8192, device="ROCm0", flash_attn="on",
            gpu_layers=999,
        ),
    )
    lease = broker.plan("conversation", request_source="test")
    assert (lease.ctk, lease.ctv, lease.device, lease.flash_attn, lease.gpu_layers) == (
        "q4_0", "f16", "ROCm0", "on", 999,
    )
    # A measured fact about this deployment's LlamaServerManager (single
    # process, no `-np`), not a guess at concurrent capacity.
    assert lease.slots == 1


def test_plan_survives_an_uncatalogued_llamacpp_tag(
    monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker,
) -> None:
    """`resolved_backend_for` said llamacpp but the catalog disagrees (a
    tag added to `roles:` before ever being catalogued, or its GGUF
    missing) — the lease must still come back, just without the
    llama.cpp-specific fields, not raise."""
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError

    monkeypatch.setattr(
        "backend.connectors.inference_client.resolved_backend_for",
        lambda settings, model: "llamacpp",
    )

    def _raise(tag, num_ctx):
        raise LlamaCppCatalogError(f"{tag!r} has no entry")

    monkeypatch.setattr("backend.runtime.llamacpp_catalog.resolve_profile", _raise)
    lease = broker.plan("conversation", request_source="test")
    assert lease.runtime_id == "llamacpp"
    assert lease.ctk is None and lease.slots is None


def test_lease_carries_reasoning_settings_from_the_routing_decision() -> None:
    """`ModelRouter` reads `reasoning_effort`/`reasoning_budget_tokens`
    from a role's own config (backend/core/router.py); the lease must
    carry the exact same values, not silently drop them."""
    router = ModelRouter({
        "roles": {"reasoning": {
            "model": "qwen3.8-27b-iq3s-64k", "tier": "quality", "num_ctx": 65536,
            "reasoning_effort": "low", "reasoning_budget_tokens": 900,
        }},
        "routing": {"reasoning": ["reasoning"]},
        "thinking": {"default": True},
    })
    broker = ModelRuntimeBroker(router=router)
    lease = broker.plan("reasoning", request_source="test")
    assert lease.reasoning_effort == "low"
    assert lease.reasoning_budget_tokens == 900


def test_from_decision_resolves_runtime_id_when_not_given(
    monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker,
) -> None:
    monkeypatch.setattr(
        "backend.connectors.inference_client.resolved_backend_for",
        lambda settings, model: "llamacpp",
    )
    decision = broker.plan("code_generation").decision
    wrapped = broker.from_decision(decision, request_source="adaptive-router")
    assert wrapped.runtime_id == "llamacpp"


@pytest.mark.asyncio
async def test_status_reports_llamacpp_kv_device_and_load_time(
    monkeypatch: pytest.MonkeyPatch, broker: ModelRuntimeBroker,
) -> None:
    """Runtime Center's real source for backend/ctk/ctv/slots/load_time —
    §11 of the 2026-09-26 llama.cpp chantier ("le monitoring doit
    utiliser les valeurs réelles disponibles")."""
    from backend.runtime.llamacpp_catalog import LlamaCppProfile

    fake_profile = LlamaCppProfile(
        tag="qwen3.8-27b-iq3s-64k", model_path="/fake.gguf", ctk="q4_0", ctv="f16",
        context=65536, device="ROCm0", flash_attn="on", gpu_layers=999,
    )
    fake_manager = SimpleNamespace(
        current_profile=fake_profile, last_load_time_s=12.3, version="fake-version-1.2.3",
    )
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: fake_manager,
    )

    status = await broker.status()

    assert status["loaded_models"][0] == {
        "name": "qwen3.8-27b-iq3s-64k", "context_length": 65536, "backend": "llamacpp",
        "ctk": "q4_0", "ctv": "f16", "device": "ROCm0", "flash_attn": "on",
        "gpu_layers": 999, "slots": 1, "load_time_s": 12.3,
    }
    assert status["llamacpp"] == {"version": "fake-version-1.2.3", "gpu_backend": "hip"}


def test_from_decision_still_honours_an_explicit_runtime_id(broker: ModelRuntimeBroker) -> None:
    """A caller that already knows the real backend (HOS-243's
    arbitration result, say) keeps the right to say so directly, no
    re-resolution overriding it."""
    decision = broker.plan("code_generation").decision
    wrapped = broker.from_decision(decision, request_source="adaptive-router",
                                   runtime_id="openrouter")
    assert wrapped.runtime_id == "openrouter"
