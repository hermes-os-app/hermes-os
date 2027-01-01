"""Opt-in OTLP tracing adapter for the Hermes OS system event bus.

The adapter deliberately sits at the existing event-bus boundary. It does not
create a second event pipeline and it never exports arbitrary event payloads by
default. The OpenTelemetry dependencies remain optional so the core runtime
can boot without an OTLP collector installed or configured.
"""

from __future__ import annotations

from typing import Any

from backend.events.system_event_bus import (
    EventSeverity,
    EventSubscriber,
    SystemEvent,
    SystemEventBus,
)


_SAFE_METADATA_KEYS = frozenset(
    {
        "mission_id",
        "task_id",
        "session_id",
        "phase",
        "role",
        "model",
        "provider",
    }
)
_MAX_SPAN_NAME_LENGTH = 128


class OtlpExporterUnavailable(RuntimeError):
    """Raised when the optional OpenTelemetry OTLP stack is unavailable."""


def _enum_value(value: Any) -> str:
    """Return the stable string value for an enum or plain value."""
    return value.value if hasattr(value, "value") else str(value)


def event_span_name(event: SystemEvent) -> str:
    """Build a stable, bounded span name from the event family and source."""
    event_type = _enum_value(event.type).strip() or "unknown"
    source = event.source.strip().replace(" ", "_") or "unknown"
    return f"hermes.{event_type}.{source}"[:_MAX_SPAN_NAME_LENGTH]


def event_span_attributes(event: SystemEvent) -> dict[str, str]:
    """Map safe event identity/correlation fields to span attributes.

    Arbitrary payload data is intentionally excluded. Event payloads are a
    control-plane boundary and may contain prompts, model output, paths or
    other data that should not be copied to an external telemetry backend.
    """
    attributes: dict[str, str] = {
        "hermes.event.id": event.id,
        "hermes.event.type": _enum_value(event.type),
        "hermes.event.source": event.source,
        "hermes.event.severity": _enum_value(event.severity),
    }

    if event.correlation_id:
        attributes["hermes.event.correlation_id"] = event.correlation_id
    if event.parent_event_id:
        attributes["hermes.event.parent_event_id"] = event.parent_event_id

    for key in sorted(_SAFE_METADATA_KEYS):
        value = event.metadata.get(key)
        if isinstance(value, (str, int, float, bool)):
            attributes[f"hermes.event.metadata.{key}"] = str(value)

    return attributes


class OtlpSystemEventExporter(EventSubscriber):
    """Export selected system events as OpenTelemetry spans.

    Construction is explicit and therefore opt-in. Call :meth:`attach` to
    subscribe the exporter to an existing :class:`SystemEventBus`. Exporting
    uses the OpenTelemetry SDK's batch processor so a telemetry collector does
    not block the event publisher for every individual event.
    """

    def __init__(
        self,
        endpoint: str,
        *,
        service_name: str = "hermes-os",
        insecure: bool = True,
    ) -> None:
        if not endpoint.strip():
            raise ValueError("OTLP endpoint must not be empty")

        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise OtlpExporterUnavailable(
                "OpenTelemetry OTLP dependencies are not installed."
            ) from exc

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=insecure)
        provider.add_span_processor(BatchSpanProcessor(exporter))

        self._provider = provider
        self._tracer = provider.get_tracer("hermes-os.observability")
        self._trace_module = trace
        self._attached_bus: SystemEventBus | None = None

    @property
    def name(self) -> str:
        return "otlp.system_events"

    def attach(self, bus: SystemEventBus) -> None:
        """Subscribe this exporter to an existing event bus."""
        if self._attached_bus is bus:
            return
        if self._attached_bus is not None:
            self._attached_bus.unsubscribe(self)
        bus.subscribe(self)
        self._attached_bus = bus

    def detach(self) -> None:
        """Unsubscribe from the attached event bus, if any."""
        if self._attached_bus is not None:
            self._attached_bus.unsubscribe(self)
            self._attached_bus = None

    def handle_event(self, event: SystemEvent) -> None:
        """Represent one Hermes event as a short-lived tracing span."""
        with self._tracer.start_as_current_span(
            event_span_name(event),
            start_time=int(event.timestamp * 1_000_000_000),
            attributes=event_span_attributes(event),
        ) as span:
            if _enum_value(event.severity) in {
                EventSeverity.ERROR.value,
                EventSeverity.CRITICAL.value,
            }:
                span.set_status(
                    self._trace_module.Status(self._trace_module.StatusCode.ERROR)
                )

    def shutdown(self) -> None:
        """Flush pending spans and release the OpenTelemetry provider."""
        self.detach()
        self._provider.shutdown()
