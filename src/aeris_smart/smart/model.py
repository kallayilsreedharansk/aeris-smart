"""SMART data types, the Message Context Builder and the Telemetry Collector."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

PRIORITIES = ("high", "normal", "low")


@dataclass(frozen=True)
class Destination:
    """A queue, topic, stream, region or endpoint a message can be sent to."""

    name: str
    region: str
    residency: str  # data-residency zone, such as "US" or "EU"
    encrypted: bool = True
    classes: frozenset = frozenset()  # message classes this destination is approved for
    ordered: bool = False  # preserves order per ordering key
    cost_per_message: float = 0.0  # relative cost, any unit, same for all destinations


@dataclass
class Telemetry:
    healthy: bool = True
    queue_depth: int = 0
    consumer_lag_ms: float = 0.0
    latency_ms: float = 50.0
    error_rate: float = 0.0


@dataclass(frozen=True)
class MessageContext:
    message_id: str
    message_class: str
    priority: str
    sla_ms: float
    sensitivity: str  # "public", "internal" or "confidential"
    residency: Optional[str] = None  # required residency zone, if any
    ordered: bool = False
    tenant: Optional[str] = None


@dataclass
class ClassProfile:
    """Defaults for one message class. Message headers can tighten them."""

    priority: str = "normal"
    sla_ms: float = 5000.0
    sensitivity: str = "internal"
    residency: Optional[str] = None
    ordered: bool = False


class ContextError(ValueError):
    pass


class MessageContextBuilder:
    """Builds the routing context from the message's headers and class profile.

    Only routing metadata is read; the message body is never inspected here.
    """

    def __init__(self, profiles: dict[str, ClassProfile]):
        self.profiles = profiles

    def build(self, message: dict) -> MessageContext:
        try:
            message_id = str(message["message_id"])
            message_class = str(message["message_class"])
        except (KeyError, TypeError) as exc:
            raise ContextError(f"message is missing {exc}") from exc
        if message_class not in self.profiles:
            raise ContextError(f"unknown message class {message_class!r}")
        profile = self.profiles[message_class]
        headers = message.get("headers", {}) or {}
        priority = headers.get("priority", profile.priority)
        if priority not in PRIORITIES:
            priority = profile.priority
        return MessageContext(
            message_id=message_id,
            message_class=message_class,
            priority=priority,
            sla_ms=float(headers.get("sla_ms", profile.sla_ms)),
            sensitivity=headers.get("sensitivity", profile.sensitivity),
            residency=headers.get("residency", profile.residency),
            ordered=bool(headers.get("ordered", profile.ordered)),
            tenant=headers.get("tenant"),
        )


class TelemetryError(RuntimeError):
    pass


@dataclass
class TelemetryCollector:
    """Reads telemetry through a source function. A source that fails for a
    destination makes that destination unknown, never assumed healthy."""

    source: Callable[[Destination], Telemetry]
    unknown: list = field(default_factory=list)

    def read(self, destinations: list[Destination]) -> dict[str, Telemetry]:
        self.unknown = []
        readings = {}
        for dest in destinations:
            try:
                readings[dest.name] = self.source(dest)
            except Exception:  # noqa: BLE001 - unknown telemetry is handled by the caller
                self.unknown.append(dest.name)
        return readings
