"""Resource-aware model runtime broker.

The broker is the common runtime-policy facade. It does not replace an
existing authoritative model selector: callers that already have a measured
RoutingDecision can create a lease from that decision directly. ResourceManager
remains the authority for physical admission and allocation.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from typing import Any, Callable

import httpx

from backend.core.router import ModelRouter, RoutingDecision
from backend.runtime.context_policy import PROFILES, profile_for
from backend.runtime.resources.resource_manager import ResourceManager
from backend.runtime.resources.resource_models import ResourceType


@dataclass(frozen=True)
class ModelLease:
    """A runtime decision plus the physical-resource reservation that backs it.

    Extended 2026-09-26 (llama.cpp chantier §3) to represent the actually
    executable runtime configuration, not just the model/role/context a
    `RoutingDecision` already carried: which engine will serve it, its KV
    cache types, GPU device, Flash Attention, slots, and reasoning
    settings. Every one of these is `None` rather than a guess when it
    does not apply (Ollama has no `ctk`/`ctv`/`flash_attn` concept) or has
    not been measured — never a fabricated number standing in for a real
    one (§19.10, "NOT_MEASURED ≠ 0"). `ResourceManager` remains the only
    capacity authority; nothing here recomputes VRAM or admission.
    """

    request_source: str
    decision: RoutingDecision
    requested_context: int | None = None
    runtime_id: str = "ollama"
    allocation_id: str | None = None
    resource_bytes: int | None = None
    # ── llama.cpp runtime configuration — None when `runtime_id` isn't
    # "llamacpp" (Ollama has no equivalent) or the tag has no catalog
    # entry yet (added but not measured).
    ctk: str | None = None
    ctv: str | None = None
    device: str | None = None
    flash_attn: str | None = None
    gpu_layers: int | None = None
    # llama-server here runs `-sm none`, one slot unless the catalogue says `slots:` —
    # one process, one request in flight at a time (verified against
    # `backend/runtime/llamacpp_server.py`'s actual argv, not assumed).
    # `1` is therefore a measured fact for this deployment, not a
    # placeholder pending a real slot count.
    slots: int | None = None
    # La fenêtre que llama-server servira réellement (`resolve_profile`
    # borne `num_ctx` au plafond du catalogue). Deux fenêtres différentes
    # sur le même tag sont deux profils : `LlamaServerManager.ensure`
    # recharge le processus entre les deux (§9.1, garde de bascule).
    served_context: int | None = None
    # ── reasoning, copied from the RoutingDecision that produced this
    # lease (backend/core/router.py, itself sourced from config/
    # models.yaml's `roles:` entries) — never invented here.
    reasoning_effort: str | None = None
    reasoning_budget_tokens: int | None = None

    @property
    def admitted(self) -> bool:
        return self.allocation_id is not None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self.decision)
        data.update(
            {
                "request_source": self.request_source,
                "requested_context": self.requested_context,
                "runtime_id": self.runtime_id,
                "allocation_id": self.allocation_id,
                "resource_bytes": self.resource_bytes,
                "admitted": self.admitted,
                "ctk": self.ctk,
                "ctv": self.ctv,
                "device": self.device,
                "flash_attn": self.flash_attn,
                "gpu_layers": self.gpu_layers,
                "slots": self.slots,
                "served_context": self.served_context,
                "reasoning_effort": self.reasoning_effort,
                "reasoning_budget_tokens": self.reasoning_budget_tokens,
            }
        )
        return data


class ModelAdmissionError(RuntimeError):
    """Raised when a lease cannot be backed by an explicit VRAM reservation."""


class ModelRuntimeBroker:
    """Shared observation, routing and physical-admission seam for local models."""

    def __init__(
        self,
        router: ModelRouter | None = None,
        ollama_url: str | None = None,
        resource_manager: ResourceManager | None = None,
        footprint_for: Callable[[RoutingDecision], int | None] | None = None,
    ) -> None:
        self._router = router or ModelRouter()
        self._select_model = self._router.select_model
        self._ollama_url = (ollama_url or "http://127.0.0.1:11434").rstrip("/")
        self._resource_manager = resource_manager
        self._footprint_for = footprint_for

    def plan(
        self,
        task_type: str,
        *,
        request_source: str = "hermes_os",
        loaded_models: list[str] | None = None,
        available_vram_gb: float | None = None,
        requested_context: int | None = None,
        role: str | None = None,
        thinking: bool | None = None,
    ) -> ModelLease:
        decision = (
            self._router.decision_for_role(role, task_type, thinking=thinking)
            if role
            else self._select_model(
                task_type,
                loaded_models=loaded_models,
                available_vram_gb=available_vram_gb,
            )
        )
        bounded = self._bound_context(decision, task_type, requested_context)
        return self._build_lease(bounded, request_source, requested_context)

    def from_decision(
        self,
        decision: RoutingDecision,
        *,
        request_source: str = "hermes_os",
        requested_context: int | None = None,
        runtime_id: str | None = None,
    ) -> ModelLease:
        """Wrap an already-authoritative decision without selecting again."""
        bounded = self._bound_context(decision, decision.task_type, requested_context)
        return self._build_lease(bounded, request_source, requested_context, runtime_id)

    def lease_for_task(
        self,
        *,
        model: str,
        task_type: str = "",
        num_ctx: int | None = None,
        request_source: str = "hermes_os",
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
        runtime_id: str | None = None,
    ) -> ModelLease:
        """Wrap an already-resolved (model, num_ctx, reasoning) triple into a
        `ModelLease`, for a caller that must never import `RoutingDecision`
        or `ModelRouter` itself.

        `RealTaskExecutor` (backend/execution/task_executor.py) is exactly
        that caller (2026-09-26, chantier llama.cpp §2/§3): its own model
        selection comes from `AdaptiveRouter`/`arbitrer()`, and
        `test_aucun_routeur_de_role_n_est_appele_depuis_l_executeur` /
        `test_l_executeur_ne_consulte_aucun_routeur` forbid it from
        importing `core.router` at all — two authorities must never be
        able to answer the same "which model/context" question. This
        method builds the `RoutingDecision` `ModelLease` needs on the
        caller's behalf, from values it already resolved, never by
        re-selecting anything.
        """
        decision = RoutingDecision(
            task_type=task_type or "",
            role="",
            model=model,
            tier="",
            reason="décision déjà arbitrée en amont",
            num_ctx=int(num_ctx) if num_ctx else 8192,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
        )
        return self.from_decision(
            decision, request_source=request_source, runtime_id=runtime_id)

    @staticmethod
    def _build_lease(
        decision: RoutingDecision,
        request_source: str,
        requested_context: int | None,
        runtime_id: str | None = None,
    ) -> ModelLease:
        """The one place a `ModelLease`'s runtime-configuration fields are
        filled in, so `plan()` and `from_decision()` cannot drift apart on
        what "the real backend for this model" or "this model's KV/device
        settings" means (§19.4: no second, parallel routing authority).

        `runtime_id=None` (both callers' new default) means "resolve it
        for real" via `resolved_backend_for`, not "default to ollama" —
        the previous hardcoded default silently mislabelled every
        llama.cpp-served lease, the exact defect
        `RealTaskExecutor._backend_id_for` was fixed for on the mission
        execution path (task_executor.py) this same day.
        """
        from backend.connectors.inference_client import resolved_backend_for
        from backend.core.config import get_settings

        resolved_runtime_id = runtime_id or resolved_backend_for(get_settings(), decision.model)

        ctk = ctv = device = flash_attn = None
        gpu_layers = slots = served_context = None
        if resolved_runtime_id == "llamacpp":
            try:
                from backend.runtime.llamacpp_catalog import resolve_profile

                profile = resolve_profile(decision.model, decision.num_ctx)
            except Exception:
                # Uncatalogued, or the GGUF is missing on this machine —
                # the lease is still valid (Ollama fallback may still
                # serve it), just without llama.cpp-specific fields.
                pass
            else:
                ctk, ctv = profile.ctk, profile.ctv
                device, flash_attn = profile.device, profile.flash_attn
                gpu_layers = profile.gpu_layers
                served_context = profile.context
                slots = profile.slots

        return ModelLease(
            request_source=request_source,
            decision=decision,
            requested_context=requested_context,
            runtime_id=resolved_runtime_id,
            ctk=ctk, ctv=ctv, device=device, flash_attn=flash_attn,
            gpu_layers=gpu_layers, slots=slots, served_context=served_context,
            reasoning_effort=decision.reasoning_effort,
            reasoning_budget_tokens=decision.reasoning_budget_tokens,
        )

    def acquire(
        self,
        lease: ModelLease,
        *,
        resource_bytes: int | None = None,
        priority: int = 0,
    ) -> ModelLease:
        """Reserve VRAM or fail closed.

        A lease is executable only when the broker can prove the corresponding
        ResourceManager reservation. Returning an unadmitted lease would let a
        caller accidentally treat planning success as execution admission.
        """
        if self._resource_manager is None:
            raise ModelAdmissionError(
                "ModelRuntimeBroker requires ResourceManager for admission"
            )

        requested = resource_bytes
        if requested is None and self._footprint_for is not None:
            requested = self._footprint_for(lease.decision)
        if requested is None or requested <= 0:
            raise ModelAdmissionError(
                f"No positive VRAM footprint is known for model {lease.decision.model!r}"
            )

        result = self._resource_manager.reserve_resources(
            requested,
            lease.runtime_id,
            ResourceType.VRAM,
            model_name=lease.decision.model,
            priority=priority,
        )
        if not result.success or result.allocation is None:
            reason = getattr(result, "reason", None) or "physical VRAM admission denied"
            raise ModelAdmissionError(f"{lease.decision.model}: {reason}")

        return replace(
            lease,
            allocation_id=result.allocation.allocation_id,
            resource_bytes=requested,
        )

    def release(self, lease: ModelLease) -> ModelLease:
        """Release a reservation once the inference attempt has ended."""
        allocation_id = lease.allocation_id
        if self._resource_manager is None or allocation_id is None:
            return lease
        self._resource_manager.release_resources(allocation_id)
        return replace(lease, allocation_id=None)

    async def status(self) -> dict[str, Any]:
        loaded = await self._ollama_ps()
        profiles = [
            {"name": profile.name, "context_ceiling": profile.context_ceiling, "purpose": profile.purpose}
            for profile in PROFILES.values()
        ]
        resource_status = self._resource_manager.get_status() if self._resource_manager else None

        # llama.cpp primaire / Ollama en repli : le modèle résident
        # llama.cpp (s'il y en a un) rejoint la même liste — lecture
        # locale, synchrone, sans requête (LlamaServerManager n'a qu'un
        # process à interroger, contrairement à /api/ps qui en liste
        # plusieurs).
        from backend.runtime.llamacpp_server import get_llamacpp_server_manager

        llamacpp_manager = get_llamacpp_server_manager()
        llamacpp_profile = llamacpp_manager.current_profile
        llamacpp_loaded = (
            [{
                "name": llamacpp_profile.tag,
                "context_length": llamacpp_profile.context,
                "backend": "llamacpp",
                "ctk": llamacpp_profile.ctk,
                "ctv": llamacpp_profile.ctv,
                "device": llamacpp_profile.device,
                "flash_attn": llamacpp_profile.flash_attn,
                "gpu_layers": llamacpp_profile.gpu_layers,
                "slots": llamacpp_profile.slots,
                "load_time_s": llamacpp_manager.last_load_time_s,
            }]
            if llamacpp_profile is not None else []
        )
        loaded_models = llamacpp_loaded + (loaded or [])

        return {
            "ollama_url": self._ollama_url,
            "reachable": loaded is not None,
            "parallelism": self._int_env("OLLAMA_NUM_PARALLEL"),
            "max_loaded_models": self._optional_int_env("OLLAMA_MAX_LOADED_MODELS"),
            "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "10m"),
            "profiles": profiles,
            "loaded_models": loaded_models,
            "loaded_count": len(loaded_models),
            "resource_manager": resource_status,
            "llamacpp": {
                "version": llamacpp_manager.version,
                # This deployment's only built backend is HIP/ROCm (see
                # experiments/kv-cache-q8-hip-fix/) — no Vulkan build has
                # ever been benchmarked here, so it is never claimed
                # available rather than guessed at.
                "gpu_backend": "hip",
            },
            "authority": {
                "routing": "ModelRouter / upstream authoritative selector",
                "admission": "ResourceManager",
                "observation": "llama-server (résident) + Ollama /api/ps",
            },
        }

    @staticmethod
    def _bound_context(
        decision: RoutingDecision,
        task_type: str,
        requested_context: int | None,
    ) -> RoutingDecision:
        if requested_context is None:
            return decision
        profile = profile_for(task_type)
        # An explicit request can only shrink the decision's window, never
        # grow it past the model's measured one. The task profile no longer
        # caps it (2026-09-26, see core/router.py::_decide).
        bounded = min(decision.num_ctx, max(1, int(requested_context)))
        return replace(decision, num_ctx=bounded, context_profile=profile.name)

    async def _ollama_ps(self) -> list[dict[str, Any]] | None:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                response = await client.get(f"{self._ollama_url}/api/ps")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError):
            return None

        raw_models = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(raw_models, list):
            return []
        result: list[dict[str, Any]] = []
        for model in raw_models:
            if not isinstance(model, dict):
                continue
            result.append(
                {
                    "name": str(model.get("name") or ""),
                    "size_vram_bytes": self._number(model.get("size_vram")),
                    "size_bytes": self._number(model.get("size")),
                    "context_length": self._number(model.get("context_length")),
                    "expires_at": self._datetime_text(model.get("expires_at")),
                }
            )
        return result

    @staticmethod
    def _number(value: object) -> int | None:
        return int(value) if isinstance(value, (int, float)) else None

    @staticmethod
    def _datetime_text(value: object) -> str | None:
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value) if value else None

    @staticmethod
    def _int_env(name: str) -> int:
        value = ModelRuntimeBroker._optional_int_env(name)
        return 1 if value is None else value

    @staticmethod
    def _optional_int_env(name: str) -> int | None:
        value = os.environ.get(name, "").strip()
        if not value:
            return None
        try:
            return max(1, int(value))
        except ValueError:
            return None
