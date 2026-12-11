"""The AERIS pipeline: five layers with a policy check between decision and action."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..records import AuditLog, DecisionRecord
from .awareness import EventAwareness, EventEnvelope, ValidationError
from .decision import IntelligentDecision, Proposal
from .execution import EnterpriseExecution, Outcome
from .feedback import ContinuousFeedback
from .orchestration import DynamicOrchestration, ExecutionPlan
from .policy import PolicyGate, PolicyResult


@dataclass
class AerisResult:
    record: DecisionRecord
    envelope: Optional[EventEnvelope] = None
    proposal: Optional[Proposal] = None
    policy: Optional[PolicyResult] = None
    plan: Optional[ExecutionPlan] = None
    outcome: Optional[Outcome] = None


class AerisPipeline:
    def __init__(
        self,
        awareness: EventAwareness,
        decision: IntelligentDecision,
        policy: PolicyGate,
        orchestration: DynamicOrchestration,
        execution: EnterpriseExecution,
        feedback: Optional[ContinuousFeedback] = None,
        audit: Optional[AuditLog] = None,
    ):
        self.awareness = awareness
        self.decision = decision
        self.policy = policy
        self.orchestration = orchestration
        self.execution = execution
        self.feedback = feedback or ContinuousFeedback()
        self.audit = audit or AuditLog()

    def process(self, event: dict, expected_action: Optional[str] = None) -> AerisResult:
        """Run one event through all five layers.

        expected_action is the known-correct action, when one is available
        (for example, from later review). Only Layer 5 uses it.
        """
        event_id = str(event.get("event_id", "unknown")) if isinstance(event, dict) else "unknown"

        # Layer 1
        try:
            envelope = self.awareness.process(event)
        except ValidationError as exc:
            record = DecisionRecord(
                "AERIS",
                event_id,
                inputs={"error": str(exc)},
                proposal="reject",
                source="rules",
                confidence=1.0,
                policy_result={"approved": True, "action": "reject", "reasons": ["invalid event"]},
                action="reject",
                outcome="invalid_event",
            )
            self.audit.append(record)
            return AerisResult(record)

        # Layer 2 (the feedback layer may have suspended model-assisted decisions)
        self.decision.model_enabled = self.decision.advisor is not None and not self.feedback.suspended
        proposal = self.decision.decide(envelope)

        # Policy check: only an approved action reaches orchestration
        policy = self.policy.check(envelope, proposal)

        # Layers 3 and 4
        plan = self.orchestration.plan(envelope, policy.action)
        outcome = self.execution.execute(envelope, plan)

        # Layer 5
        self.feedback.observe(proposal, outcome, expected_action)

        record = DecisionRecord(
            "AERIS",
            envelope.event_id,
            inputs={
                "event_type": envelope.event_type,
                "features": proposal.features,
                "sensitivity": envelope.sensitivity,
                "provenance": envelope.provenance,
            },
            proposal=proposal.action,
            source=proposal.source,
            confidence=proposal.confidence,
            rationale=proposal.rationale,
            policy_result=policy.to_dict(),
            action=policy.action,
            outcome=outcome.status,
            details={
                "workflow": plan.workflow.name if plan.workflow else None,
                "plan_reason": plan.reason,
                "alternate": plan.is_alternate,
                "evidence": outcome.evidence,
                "advisor": proposal.advisor,
            },
        )
        self.audit.append(record)
        return AerisResult(record, envelope, proposal, policy, plan, outcome)
