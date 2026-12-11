"""Ready-made configurations for the two scenarios in the AERIS and SMART paper.

- Retail orders during a seasonal spike (AERIS)
- Financial alerts while a region is degraded (SMART)

They are illustrative configurations used by the examples, the simulation and
the AWS deployment. Real deployments supply their own schemas, policies,
workflows, services and destinations.
"""

from __future__ import annotations

from typing import Callable, Optional

from .advisors.base import Advisor
from .aeris import (
    AerisPipeline,
    ContinuousFeedback,
    DecisionSpec,
    DynamicOrchestration,
    EnterpriseExecution,
    EventAwareness,
    IntelligentDecision,
    PolicyGate,
    Step,
    Workflow,
)
from .records import AuditLog
from .smart import (
    AdaptiveDecisionEngine,
    CandidateGenerator,
    ClassProfile,
    Destination,
    FallbackController,
    MessageContextBuilder,
    PolicyGuardrailEngine,
    SmartRouter,
    TelemetryCollector,
)

# --------------------------------------------------------------------------------------
# AERIS: retail orders
# --------------------------------------------------------------------------------------
ORDER_ACTIONS = ["fulfill", "review", "reject"]
HIGH_VALUE = 2000.0


def order_rules(env) -> tuple[str, float, str]:
    """Deterministic baseline: a fixed fraud-score threshold."""
    score = float(env.payload.get("fraud_score", 0.0))
    if score >= 0.9:
        return "reject", 0.9, f"fraud score {score:.2f} at or above 0.90"
    if score >= 0.6:
        return "review", 0.75, f"fraud score {score:.2f} between 0.60 and 0.90"
    return "fulfill", 0.8, f"fraud score {score:.2f} below 0.60"


def order_features(env) -> dict:
    """The only order data an advisor sees: decision features, no personal data."""
    p, c = env.payload, env.context
    return {
        "amount": p.get("amount"),
        "fraud_score": p.get("fraud_score"),
        "device_risk": p.get("device_risk"),
        "address_mismatch": p.get("address_mismatch"),
        "customer_tier": c.get("customer_tier", "standard"),
        "new_customer": c.get("new_customer", False),
    }


def high_value_review(env, proposal) -> Optional[tuple[str, str]]:
    amount = float(env.payload.get("amount", 0))
    if proposal.action == "fulfill" and amount >= HIGH_VALUE and float(env.payload.get("fraud_score", 0)) >= 0.3:
        return "review", f"order of {amount:.0f} with fraud score at or above 0.30 needs a person"
    return None


def confident_reject_only(env, proposal) -> Optional[tuple[str, str]]:
    if proposal.action == "reject" and proposal.confidence < 0.85:
        return "review", f"rejection confidence {proposal.confidence:.2f} below 0.85"
    return None


def order_workflows(dispatch_service: str = "dispatch_command") -> dict[str, list[Workflow]]:
    return {
        "fulfill": [
            Workflow(
                "fulfill_primary",
                (
                    Step("reserve", "inventory_primary", compensate="release_primary"),
                    Step("authorize", "payments", compensate="void_payment"),
                    Step("ship", "fulfillment_primary"),
                    Step("notify_inventory", dispatch_service),
                ),
            ),
            Workflow(
                "fulfill_alternate_region",
                (
                    Step("reserve", "inventory_alternate", compensate="release_alternate"),
                    Step("authorize", "payments", compensate="void_payment"),
                    Step("ship", "fulfillment_alternate"),
                    Step("notify_inventory", dispatch_service),
                ),
            ),
        ],
        "review": [Workflow("manual_review", (Step("queue_for_review", "review_queue"),))],
        "reject": [Workflow("reject_order", (Step("notify_customer", "notifications"),))],
    }


ORDER_SERVICES = [
    "inventory_primary",
    "release_primary",
    "inventory_alternate",
    "release_alternate",
    "payments",
    "void_payment",
    "fulfillment_primary",
    "fulfillment_alternate",
    "review_queue",
    "notifications",
    "dispatch_command",
]


def build_order_pipeline(
    services: dict[str, Callable],
    health: Callable[[str], bool] = lambda s: True,
    advisor: Optional[Advisor] = None,
    enrichers=(),
    audit: Optional[AuditLog] = None,
    clock=None,
    feedback: Optional[ContinuousFeedback] = None,
) -> AerisPipeline:
    kwargs = {"clock": clock} if clock else {}
    awareness = EventAwareness({"order_created": ["order_id", "amount", "fraud_score"]}, enrichers=enrichers, **kwargs)
    decision = IntelligentDecision(
        {
            "order_created": DecisionSpec(
                "Decide whether to fulfill, review or reject this order",
                ORDER_ACTIONS,
                order_rules,
                order_features,
                min_confidence=0.7,
            )
        },
        advisor=advisor,
    )
    policy = PolicyGate(
        [("high_value_review", high_value_review), ("confident_reject_only", confident_reject_only)],
        allowed_actions=set(ORDER_ACTIONS),
    )
    orchestration = DynamicOrchestration(order_workflows(), health)
    execution = EnterpriseExecution(services, max_attempts=2, **kwargs)
    return AerisPipeline(awareness, decision, policy, orchestration, execution, feedback, audit)


# --------------------------------------------------------------------------------------
# SMART: financial alerts and statements
# --------------------------------------------------------------------------------------
MESSAGE_PROFILES = {
    "fraud_alert": ClassProfile("high", 1000, "confidential", residency="US"),
    "transaction_alert": ClassProfile("high", 3000, "confidential", residency="US"),
    "inventory_command": ClassProfile("normal", 5000, "internal", residency="US", ordered=True),
    "statement": ClassProfile("low", 3_600_000, "confidential"),
    "marketing": ClassProfile("low", 86_400_000, "public"),
}

ALL = frozenset(MESSAGE_PROFILES)
DESTINATIONS = [
    Destination("us-east-primary", "us-east-1", "US", True, ALL, ordered=True, cost_per_message=1.0),
    Destination("us-west-secondary", "us-west-2", "US", True, ALL, ordered=True, cost_per_message=1.4),
    Destination("eu-central", "eu-central-1", "EU", True, ALL, ordered=False, cost_per_message=0.9),
    Destination(
        "bulk-unencrypted", "us-east-1", "US", False, frozenset({"statement", "marketing"}), cost_per_message=0.3
    ),
]
HOLDING = Destination("holding-us", "us-east-1", "US", True, ALL, ordered=True, cost_per_message=0.0)
DEFAULT_ROUTES = {name: "us-east-primary" for name in MESSAGE_PROFILES}


def build_router(
    telemetry_source: Callable,
    transport,
    advisor: Optional[Advisor] = None,
    audit: Optional[AuditLog] = None,
    adaptive: bool = True,
    destinations: Optional[list[Destination]] = None,
    guardrails: Optional[PolicyGuardrailEngine] = None,
    engine: Optional[AdaptiveDecisionEngine] = None,
) -> SmartRouter:
    destinations = destinations or DESTINATIONS
    return SmartRouter(
        MessageContextBuilder(MESSAGE_PROFILES),
        TelemetryCollector(telemetry_source),
        CandidateGenerator(destinations),
        guardrails or PolicyGuardrailEngine(),
        engine or AdaptiveDecisionEngine(advisor=advisor),
        transport,
        FallbackController(DEFAULT_ROUTES, destinations, HOLDING),
        audit,
        adaptive,
    )
