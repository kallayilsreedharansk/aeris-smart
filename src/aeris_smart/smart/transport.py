"""SMART Transport Adapter and Fallback and Recovery Controller."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol

from .model import Destination, MessageContext


class TransportError(RuntimeError):
    pass


class Transport(Protocol):
    def send(self, destination: Destination, message: dict) -> str:
        """Send the message and return a receipt id, or raise TransportError."""


@dataclass
class InMemoryTransport:
    """Keeps sent messages in memory. Destinations in `failing` raise TransportError."""

    sent: list = field(default_factory=list)
    failing: set = field(default_factory=set)

    def send(self, destination: Destination, message: dict) -> str:
        if destination.name in self.failing:
            raise TransportError(f"{destination.name} rejected the message")
        self.sent.append((destination.name, message.get("message_id")))
        return f"{destination.name}:{len(self.sent)}"


@dataclass
class FallbackDecision:
    destination: Optional[Destination]
    action: str  # "fallback_route" or "deferred"
    reason: str


class FallbackController:
    """SMART-P4, Deterministic Fallback: a fixed safe route per message class.

    The fallback route must itself pass the guardrails; if it does not, or it
    is unhealthy, the message is deferred to a holding destination for retry
    or human review, never sent somewhere the policies forbid.
    """

    def __init__(
        self, default_routes: dict[str, str], destinations: list[Destination], holding: Optional[Destination] = None
    ):
        self.default_routes = default_routes
        self.by_name = {d.name: d for d in destinations}
        self.holding = holding

    def decide(
        self, ctx: MessageContext, permitted: list[Destination], healthy: set[str], why: str
    ) -> FallbackDecision:
        name = self.default_routes.get(ctx.message_class)
        allowed = {d.name for d in permitted}
        if name and name in allowed and name in healthy:
            return FallbackDecision(self.by_name[name], "fallback_route", f"{why}; using default route {name}")
        detail = (
            "no default route"
            if not name
            else (
                f"default route {name} is not permitted"
                if name not in allowed
                else f"default route {name} is unhealthy"
            )
        )
        return FallbackDecision(self.holding, "deferred", f"{why}; {detail}; deferred for retry or review")
