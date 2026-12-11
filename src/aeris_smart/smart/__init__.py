"""SMART: Self-Managing Adaptive Routing and Transport.

Policy first, then adaptive scoring, then a safe route, with every decision
recorded. The eight functional components map to:

- Message Context Builder        -> model.MessageContextBuilder
- Telemetry Collector            -> model.TelemetryCollector
- Policy Guardrail Engine        -> guardrails.PolicyGuardrailEngine
- Candidate Generator            -> guardrails.CandidateGenerator
- Adaptive Decision Engine       -> engine.AdaptiveDecisionEngine
- Transport Adapter              -> transport.Transport (InMemoryTransport, aws.SqsTransport)
- Fallback and Recovery Controller -> transport.FallbackController
- Outcome and Explanation Recorder -> records.AuditLog, used by router.SmartRouter
"""

from .engine import AdaptiveDecisionEngine, Selection
from .guardrails import DEFAULT_GUARDRAILS, CandidateGenerator, PolicyGuardrailEngine
from .model import (
    ClassProfile,
    ContextError,
    Destination,
    MessageContext,
    MessageContextBuilder,
    Telemetry,
    TelemetryCollector,
)
from .router import RouteDecision, SmartRouter
from .transport import FallbackController, InMemoryTransport, TransportError

__all__ = [
    "AdaptiveDecisionEngine",
    "CandidateGenerator",
    "ClassProfile",
    "ContextError",
    "DEFAULT_GUARDRAILS",
    "Destination",
    "FallbackController",
    "InMemoryTransport",
    "MessageContext",
    "MessageContextBuilder",
    "PolicyGuardrailEngine",
    "RouteDecision",
    "Selection",
    "SmartRouter",
    "Telemetry",
    "TelemetryCollector",
    "TransportError",
]
