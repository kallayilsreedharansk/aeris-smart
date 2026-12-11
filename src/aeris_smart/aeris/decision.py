"""AERIS Layer 2, Intelligent Decision.

Produces a proposal with confidence and rationale, never an action. Rules are
always evaluated; an advisor (for example, a model) is consulted only when it
is enabled, and its answer is used only above the confidence threshold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from ..advisors.base import Advisor, AdvisorError
from .awareness import EventEnvelope


@dataclass
class Proposal:
    action: str
    confidence: float
    rationale: str
    source: str  # "model", "rules" or "fallback"
    advisor: Optional[str] = None
    features: dict = field(default_factory=dict)


@dataclass
class DecisionSpec:
    """What is being decided for one event type.

    rules(envelope) -> (action, confidence, rationale): the deterministic path.
    features(envelope) -> dict: the only data the advisor sees.
    """

    task: str
    options: list[str]
    rules: Callable[[EventEnvelope], tuple[str, float, str]]
    features: Callable[[EventEnvelope], dict]
    min_confidence: float = 0.7


class IntelligentDecision:
    def __init__(self, specs: dict[str, DecisionSpec], advisor: Optional[Advisor] = None):
        self.specs = specs
        self.advisor = advisor
        self.model_enabled = advisor is not None

    def decide(self, envelope: EventEnvelope) -> Proposal:
        spec = self.specs[envelope.event_type]
        features = spec.features(envelope)
        action, confidence, rationale = spec.rules(envelope)
        rules_proposal = Proposal(action, confidence, rationale, "rules", None, features)

        if self.advisor is None or not self.model_enabled:
            return rules_proposal
        try:
            advice = self.advisor.advise(spec.task, features, spec.options)
        except AdvisorError as exc:
            rules_proposal.source = "fallback"
            rules_proposal.rationale = f"{rationale} (advisor unavailable: {exc})"
            return rules_proposal
        if advice.confidence < spec.min_confidence:
            rules_proposal.source = "fallback"
            rules_proposal.rationale = (
                f"{rationale} (advisor confidence {advice.confidence:.2f} below {spec.min_confidence:.2f})"
            )
            return rules_proposal
        return Proposal(advice.choice, advice.confidence, advice.rationale, "model", advice.advisor, features)
