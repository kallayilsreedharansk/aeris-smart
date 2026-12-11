"""AERIS Layer 3, Dynamic Orchestration.

Turns an approved action into an execution plan: which workflow, which
services, in which order, and how to undo each step. When a service in the
preferred workflow is unhealthy, it selects an alternate workflow.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .awareness import EventEnvelope


@dataclass(frozen=True)
class Step:
    name: str
    service: str
    compensate: Optional[str] = None  # service that undoes this step


@dataclass(frozen=True)
class Workflow:
    name: str
    steps: tuple[Step, ...]

    @property
    def services(self) -> set[str]:
        return {s.service for s in self.steps}


@dataclass
class ExecutionPlan:
    action: str
    workflow: Optional[Workflow]  # None means no safe workflow: defer
    reason: str
    skipped: list[str] = field(default_factory=list)

    @property
    def is_alternate(self) -> bool:
        return bool(self.skipped) and self.workflow is not None


class DynamicOrchestration:
    """workflows: action -> workflows in order of preference.
    health(service) -> True when the service can take work."""

    def __init__(self, workflows: dict[str, list[Workflow]], health: Callable[[str], bool] = lambda s: True):
        self.workflows = workflows
        self.health = health

    def plan(self, envelope: EventEnvelope, action: str) -> ExecutionPlan:
        options = self.workflows.get(action)
        if not options:
            return ExecutionPlan(action, None, f"no workflow is registered for {action!r}")
        skipped = []
        for workflow in options:
            down = sorted(s for s in workflow.services if not self.health(s))
            if not down:
                reason = "preferred workflow" if not skipped else f"alternate workflow; skipped {skipped}"
                return ExecutionPlan(action, workflow, reason, skipped)
            skipped.append(f"{workflow.name} ({', '.join(down)} unhealthy)")
        return ExecutionPlan(action, None, f"every workflow has an unhealthy service: {skipped}", skipped)
