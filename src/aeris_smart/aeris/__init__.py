"""AERIS: Adaptive Enterprise Reasoning and Intelligent Systems.

Five layers that separate understanding an event, deciding what it means,
planning, acting, and learning from the outcome, with a policy check between
decision and action.
"""

from .awareness import EventAwareness, EventEnvelope, ValidationError
from .decision import DecisionSpec, IntelligentDecision, Proposal
from .execution import CircuitBreaker, EnterpriseExecution, Outcome
from .feedback import ContinuousFeedback, ImprovementSignal
from .orchestration import DynamicOrchestration, ExecutionPlan, Step, Workflow
from .pipeline import AerisPipeline, AerisResult
from .policy import PolicyGate, PolicyResult

__all__ = [
    "AerisPipeline",
    "AerisResult",
    "CircuitBreaker",
    "ContinuousFeedback",
    "DecisionSpec",
    "DynamicOrchestration",
    "EnterpriseExecution",
    "EventAwareness",
    "EventEnvelope",
    "ExecutionPlan",
    "ImprovementSignal",
    "IntelligentDecision",
    "Outcome",
    "PolicyGate",
    "PolicyResult",
    "Proposal",
    "Step",
    "ValidationError",
    "Workflow",
]
