"""AERIS Layer 5, Continuous Feedback.

Measures outcomes and governs how learning affects future decisions. It can
suspend model-assisted decisions when their error rate is too high, but it
never changes a model, threshold or policy by itself: it emits improvement
signals for people to review (AERIS-P5, Controlled Learning).
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Optional

from .decision import Proposal
from .execution import Outcome


@dataclass
class ImprovementSignal:
    kind: str
    detail: str
    status: str = "awaiting_review"


@dataclass
class ContinuousFeedback:
    window: int = 50
    max_error_rate: float = 0.25
    min_samples: int = 20
    suspended: bool = False
    signals: list[ImprovementSignal] = field(default_factory=list)
    outcomes: Counter = field(default_factory=Counter)
    sources: Counter = field(default_factory=Counter)

    def __post_init__(self):
        self._model_errors: deque = deque(maxlen=self.window)

    def observe(self, proposal: Optional[Proposal], outcome: Outcome, expected_action: Optional[str] = None) -> None:
        self.outcomes[outcome.status] += 1
        if proposal is None:
            return
        self.sources[proposal.source] += 1
        if proposal.source == "model" and expected_action is not None:
            self._model_errors.append(proposal.action != expected_action)
            if not self.suspended and len(self._model_errors) >= self.min_samples:
                rate = sum(self._model_errors) / len(self._model_errors)
                if rate > self.max_error_rate:
                    self.suspended = True
                    self.signals.append(
                        ImprovementSignal(
                            "suspend_model",
                            f"model error rate {rate:.2f} exceeded {self.max_error_rate:.2f} over "
                            f"{len(self._model_errors)} decisions; rules are in use until a person resumes it",
                        )
                    )

    def model_error_rate(self) -> Optional[float]:
        if not self._model_errors:
            return None
        return sum(self._model_errors) / len(self._model_errors)

    def resume(self, approved_by: str) -> None:
        """Resume model-assisted decisions after human review."""
        if not approved_by:
            raise ValueError("resuming requires a named approver")
        self.suspended = False
        self._model_errors.clear()
        self.signals.append(ImprovementSignal("resume_model", f"resumed by {approved_by}", "approved"))
