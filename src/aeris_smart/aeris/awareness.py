"""AERIS Layer 1, Event Awareness.

Turns a raw event into a trustworthy, contextualized envelope before any
intelligent action: validation, normalization, enrichment, provenance and
sensitivity labels. Its output is an envelope, never a decision.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

DEFAULT_SENSITIVE_FIELDS = ("card_number", "email", "phone", "ssn", "address", "date_of_birth")


class ValidationError(ValueError):
    """The event does not meet its schema and is rejected before any decision."""


@dataclass
class EventEnvelope:
    event_id: str
    event_type: str
    payload: dict
    context: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    sensitivity: str = "internal"


def _normalize_key(key: str) -> str:
    return str(key).strip().lower().replace("-", "_").replace(" ", "_")


class EventAwareness:
    """Validates, normalizes and enriches events.

    schemas: event_type -> required payload fields.
    enrichers: functions(payload) -> dict of extra context, such as customer
    tier or service health. An enricher that fails is noted, not fatal.
    """

    def __init__(
        self,
        schemas: dict[str, Iterable[str]],
        enrichers: Iterable[Callable[[dict], dict]] = (),
        sensitive_fields: Iterable[str] = DEFAULT_SENSITIVE_FIELDS,
        schema_version: str = "1",
        clock: Callable[[], float] = time.time,
    ):
        self.schemas = {k: tuple(v) for k, v in schemas.items()}
        self.enrichers = list(enrichers)
        self.sensitive_fields = set(sensitive_fields)
        self.schema_version = schema_version
        self.clock = clock

    def process(self, event: dict) -> EventEnvelope:
        if not isinstance(event, dict):
            raise ValidationError("event must be an object")
        event = {_normalize_key(k): v for k, v in event.items()}
        for name in ("event_id", "event_type", "payload"):
            if name not in event:
                raise ValidationError(f"missing field {name!r}")
        event_type = str(event["event_type"])
        if event_type not in self.schemas:
            raise ValidationError(f"unknown event type {event_type!r}")
        if not isinstance(event["payload"], dict):
            raise ValidationError("payload must be an object")
        payload = {_normalize_key(k): v for k, v in event["payload"].items()}
        missing = [f for f in self.schemas[event_type] if f not in payload]
        if missing:
            raise ValidationError(f"payload is missing {missing}")

        context: dict = {}
        errors = []
        for enrich in self.enrichers:
            try:
                context.update(enrich(payload) or {})
            except Exception as exc:  # noqa: BLE001 - enrichment is best effort
                errors.append(f"{getattr(enrich, '__name__', 'enricher')}: {exc}")
        if errors:
            context["enrichment_errors"] = errors

        sensitivity = "confidential" if self.sensitive_fields & set(payload) else "internal"
        provenance = {
            "source": event.get("source", "unknown"),
            "received_at": self.clock(),
            "schema_version": self.schema_version,
        }
        return EventEnvelope(str(event["event_id"]), event_type, payload, context, provenance, sensitivity)
