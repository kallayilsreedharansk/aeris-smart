"""The SMART router: context, telemetry, policy first, then scoring, then a safe route.

SMART decides which destination a message goes to. It does not replace retry,
dead-letter, idempotency or ordering patterns once the message arrives.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from ..records import AuditLog, DecisionRecord
from .engine import AdaptiveDecisionEngine
from .guardrails import CandidateGenerator, PolicyGuardrailEngine
from .model import ContextError, MessageContextBuilder, TelemetryCollector
from .transport import FallbackController, Transport, TransportError


@dataclass
class RouteDecision:
    destination: Optional[str]
    action: str  # "routed", "fallback_route", "deferred" or "rejected"
    receipt: Optional[str]
    record: DecisionRecord


class SmartRouter:
    def __init__(
        self,
        context_builder: MessageContextBuilder,
        telemetry: TelemetryCollector,
        candidates: CandidateGenerator,
        guardrails: PolicyGuardrailEngine,
        engine: AdaptiveDecisionEngine,
        transport: Transport,
        fallback: FallbackController,
        audit: Optional[AuditLog] = None,
        adaptive: bool = True,
    ):
        self.context_builder = context_builder
        self.telemetry = telemetry
        self.candidates = candidates
        self.guardrails = guardrails
        self.engine = engine
        self.transport = transport
        self.fallback = fallback
        self.audit = audit or AuditLog()
        self.adaptive = adaptive  # False: always use the deterministic default route

    def route(self, message: dict, now: Optional[float] = None) -> RouteDecision:
        now = time.time() if now is None else now
        try:
            ctx = self.context_builder.build(message)
        except ContextError as exc:
            record = DecisionRecord(
                "SMART",
                str(message.get("message_id", "unknown")),
                inputs={"error": str(exc)},
                proposal="reject",
                source="rules",
                confidence=1.0,
                policy_result={"permitted": [], "excluded": {}},
                action="rejected",
                outcome="invalid_message",
            )
            self.audit.append(record)
            return RouteDecision(None, "rejected", None, record)

        candidates = self.candidates.candidates(ctx)
        permitted, excluded = self.guardrails.filter(ctx, candidates)
        readings = self.telemetry.read(permitted)
        healthy = [d for d in permitted if d.name in readings and readings[d.name].healthy]
        for d in permitted:
            if d.name in self.telemetry.unknown:
                excluded[d.name] = "telemetry unavailable"
            elif not readings[d.name].healthy:
                excluded[d.name] = "unhealthy"
        healthy_names = {d.name for d in healthy}

        selection = None
        if self.adaptive:
            selection = self.engine.select(ctx, healthy, readings, now)
        if selection is not None and selection.destination is not None:
            target, action, source, confidence, reason = (
                selection.destination,
                "routed",
                selection.source,
                selection.confidence,
                selection.reason,
            )
        else:
            why = selection.reason if selection is not None else "adaptive routing is off"
            fb = self.fallback.decide(ctx, permitted, healthy_names, why)
            target, action, source, confidence, reason = fb.destination, fb.action, "fallback", 1.0, fb.reason

        receipt, outcome = None, "not_sent"
        if target is not None:
            try:
                receipt = self.transport.send(target, message)
                outcome = "delivered_to_transport"
            except TransportError as exc:
                fb = self.fallback.decide(ctx, permitted, healthy_names - {target.name}, f"send failed: {exc}")
                reason = f"{reason}; {fb.reason}"
                action, source = fb.action, "fallback"
                target = fb.destination
                if target is not None:
                    try:
                        receipt = self.transport.send(target, message)
                        outcome = "delivered_to_transport"
                    except TransportError:
                        outcome = "send_failed"

        record = DecisionRecord(
            "SMART",
            ctx.message_id,
            inputs={
                "message_class": ctx.message_class,
                "priority": ctx.priority,
                "sla_ms": ctx.sla_ms,
                "sensitivity": ctx.sensitivity,
                "residency": ctx.residency,
                "ordered": ctx.ordered,
            },
            proposal=selection.destination.name if selection and selection.destination else None,
            source=source,
            confidence=confidence,
            rationale=reason,
            policy_result={"permitted": [d.name for d in permitted], "excluded": excluded},
            action=target.name if target is not None else action,
            outcome=outcome,
            details={
                "scores": selection.scores if selection else {},
                "route_action": action,
                "switched": bool(selection and selection.switched),
            },
        )
        if record.proposal is None:
            record.proposal = f"fallback:{target.name}" if target is not None else "defer"
        self.audit.append(record)
        return RouteDecision(target.name if target is not None else None, action, receipt, record)
