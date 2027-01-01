"""Optional observability adapters for Hermes OS."""

from .otlp import (
    OtlpExporterUnavailable,
    OtlpSystemEventExporter,
    event_span_attributes,
    event_span_name,
)

__all__ = [
    "OtlpExporterUnavailable",
    "OtlpSystemEventExporter",
    "event_span_attributes",
    "event_span_name",
]
