"""AERIS Layer 4, Enterprise Execution.

Runs the plan's steps against services with bounded retries and a circuit
breaker per service. If a step fails, completed steps are compensated in
reverse order. The output is the outcome plus execution evidence.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .awareness import EventEnvelope
from .orchestration import ExecutionPlan


@dataclass
class Outcome:
    status: str  # succeeded, compensated, failed or deferred
    evidence: list[dict] = field(default_factory=list)


class CircuitBreaker:
    def __init__(self, threshold: int = 3, reset_after: float = 30.0, clock: Callable[[], float] = time.time):
        self.threshold = threshold
        self.reset_after = reset_after
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        if self.clock() - self.opened_at >= self.reset_after:
            self.opened_at = None  # half-open: let one call through
            self.failures = self.threshold - 1
            return True
        return False

    def record(self, ok: bool) -> None:
        if ok:
            self.failures = 0
            self.opened_at = None
        else:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = self.clock()


class EnterpriseExecution:
    """services: name -> function(envelope) that performs the step and raises on failure."""

    def __init__(
        self,
        services: dict[str, Callable[[EventEnvelope], Any]],
        max_attempts: int = 2,
        breaker_threshold: int = 3,
        breaker_reset: float = 30.0,
        clock: Callable[[], float] = time.time,
    ):
        self.services = services
        self.max_attempts = max_attempts
        self.breakers = {name: CircuitBreaker(breaker_threshold, breaker_reset, clock) for name in services}

    def _call(self, service: str, envelope: EventEnvelope, evidence: list[dict]) -> bool:
        breaker = self.breakers[service]
        for attempt in range(1, self.max_attempts + 1):
            if not breaker.allow():
                evidence.append({"service": service, "attempt": attempt, "result": "circuit_open"})
                return False
            try:
                self.services[service](envelope)
            except Exception as exc:  # noqa: BLE001 - recorded as evidence
                breaker.record(False)
                evidence.append({"service": service, "attempt": attempt, "result": "error", "error": str(exc)[:200]})
                continue
            breaker.record(True)
            evidence.append({"service": service, "attempt": attempt, "result": "ok"})
            return True
        return False

    def execute(self, envelope: EventEnvelope, plan: ExecutionPlan) -> Outcome:
        if plan.workflow is None:
            return Outcome("deferred", [{"reason": plan.reason}])
        evidence: list[dict] = []
        done = []
        for step in plan.workflow.steps:
            if self._call(step.service, envelope, evidence):
                done.append(step)
                continue
            compensated = False
            for finished in reversed(done):
                if finished.compensate:
                    compensated = self._call(finished.compensate, envelope, evidence) or compensated
            return Outcome("compensated" if compensated else "failed", evidence)
        return Outcome("succeeded", evidence)
