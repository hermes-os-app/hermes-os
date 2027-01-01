from __future__ import annotations

from backend.events.system_event_bus import EventSeverity, SystemEvent, SystemEventType
from backend.observability.otlp import event_span_attributes, event_span_name


def _event(**overrides: object) -> SystemEvent:
    values = {
        "id": "event-123",
        "type": SystemEventType.RUNTIME,
        "source": "runtime.health",
        "timestamp": 1000.5,
        "severity": EventSeverity.INFO,
        "payload": {
            "prompt": "secret prompt",
            "model_output": "private result",
            "path": "/home/alice/private.txt",
        },
        "metadata": {
            "mission_id": "mission-1",
            "phase": "execution",
            "provider": "ollama",
            "unexpected_secret": "do-not-export",
        },
        "correlation_id": "corr-1",
        "parent_event_id": "parent-1",
    }
    values.update(overrides)
    return SystemEvent(**values)


def test_event_span_name_is_stable_and_bounded_to_identity() -> None:
    event = _event(source=" runtime.health ")

    assert event_span_name(event) == "hermes.runtime.runtime.health"


def test_event_span_attributes_keep_identity_and_safe_metadata_only() -> None:
    attributes = event_span_attributes(_event())

    assert attributes == {
        "hermes.event.id": "event-123",
        "hermes.event.type": "runtime",
        "hermes.event.source": "runtime.health",
        "hermes.event.severity": "info",
        "hermes.event.correlation_id": "corr-1",
        "hermes.event.parent_event_id": "parent-1",
        "hermes.event.metadata.mission_id": "mission-1",
        "hermes.event.metadata.phase": "execution",
        "hermes.event.metadata.provider": "ollama",
    }
    assert "prompt" not in attributes
    assert "model_output" not in attributes
    assert "path" not in attributes
    assert "unexpected_secret" not in attributes


def test_event_span_attributes_omit_empty_correlation_fields() -> None:
    attributes = event_span_attributes(
        _event(correlation_id="", parent_event_id="", metadata={})
    )

    assert "hermes.event.correlation_id" not in attributes
    assert "hermes.event.parent_event_id" not in attributes


def test_event_span_attributes_normalize_plain_values() -> None:
    event = _event(
        type="mission",
        severity="warning",
        metadata={"mission_id": 42, "task_id": True},
    )

    attributes = event_span_attributes(event)

    assert attributes["hermes.event.type"] == "mission"
    assert attributes["hermes.event.severity"] == "warning"
    assert attributes["hermes.event.metadata.mission_id"] == "42"
    assert attributes["hermes.event.metadata.task_id"] == "True"
