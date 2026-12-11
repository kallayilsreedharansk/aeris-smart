"""The AERIS policy check, between decision (Layer 2) and orchestration (Layer 3).

Each policy looks at the envelope and the proposal and either passes it or
names a safer action with a reason. Only an approved action reaches Layer 3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .awareness import EventEnvelope
from .decision import Proposal

# A policy returns None to pass, or (override_action, reason).
Policy = Callable[[EventEnvelope, Proposal], Optional[tuple[str, str]]]


@dataclass
class PolicyResult:
    approved: bool  # True when the proposal passed unchanged
    action: str  # the action allowed to proceed
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"approved": self.approved, "action": self.action, "reasons": list(self.reasons)}


class PolicyGate:
    def __init__(self, policies: list[tuple[str, Policy]], allowed_actions: Optional[set[str]] = None):
        self.policies = policies
        self.allowed_actions = allowed_actions

    def check(self, envelope: EventEnvelope, proposal: Proposal) -> PolicyResult:
        if self.allowed_actions is not None and proposal.action not in self.allowed_actions:
            return PolicyResult(False, "human_review", [f"action {proposal.action!r} is not allowed"])
        for name, policy in self.policies:
            verdict = policy(envelope, proposal)
            if verdict is not None:
                override, reason = verdict
                return PolicyResult(False, override, [f"{name}: {reason}"])
        return PolicyResult(True, proposal.action, ["all policies passed"])
