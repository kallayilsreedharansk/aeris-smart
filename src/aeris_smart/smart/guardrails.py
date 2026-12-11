"""SMART Candidate Generator and Policy Guardrail Engine.

SMART-P1, Policy Before Optimization: candidates are filtered on approval,
security, residency and ordering before any scoring takes place.
"""

from __future__ import annotations

from typing import Callable, Optional

from .model import Destination, MessageContext

# A guardrail returns None to pass, or a reason for excluding the destination.
Guardrail = Callable[[MessageContext, Destination], Optional[str]]


def approved_for_class(ctx: MessageContext, dest: Destination) -> Optional[str]:
    if ctx.message_class not in dest.classes:
        return f"not approved for {ctx.message_class}"
    return None


def encryption(ctx: MessageContext, dest: Destination) -> Optional[str]:
    if ctx.sensitivity != "public" and not dest.encrypted:
        return f"not encrypted, message is {ctx.sensitivity}"
    return None


def residency(ctx: MessageContext, dest: Destination) -> Optional[str]:
    if ctx.residency and dest.residency != ctx.residency:
        return f"residency {dest.residency}, message requires {ctx.residency}"
    return None


def ordering(ctx: MessageContext, dest: Destination) -> Optional[str]:
    if ctx.ordered and not dest.ordered:
        return "does not preserve ordering"
    return None


DEFAULT_GUARDRAILS: list[tuple[str, Guardrail]] = [
    ("approved_destination", approved_for_class),
    ("encryption", encryption),
    ("residency", residency),
    ("ordering", ordering),
]


class CandidateGenerator:
    """Produces the destinations registered for a message's class."""

    def __init__(self, destinations: list[Destination]):
        self.destinations = list(destinations)

    def candidates(self, ctx: MessageContext) -> list[Destination]:
        return [d for d in self.destinations if ctx.message_class in d.classes]


class PolicyGuardrailEngine:
    def __init__(self, guardrails: Optional[list[tuple[str, Guardrail]]] = None):
        self.guardrails = list(guardrails if guardrails is not None else DEFAULT_GUARDRAILS)

    def filter(self, ctx: MessageContext, candidates: list[Destination]) -> tuple[list[Destination], dict[str, str]]:
        permitted, excluded = [], {}
        for dest in candidates:
            reason = next((f"{name}: {r}" for name, g in self.guardrails if (r := g(ctx, dest))), None)
            if reason:
                excluded[dest.name] = reason
            else:
                permitted.append(dest)
        return permitted, excluded

    def allows(self, ctx: MessageContext, dest: Destination) -> bool:
        return not self.filter(ctx, [dest])[1]
