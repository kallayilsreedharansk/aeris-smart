from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Protocol


class AdvisorError(Exception):
    """Raised when an advisor cannot give usable advice."""


@dataclass(frozen=True)
class Advice:
    choice: str
    confidence: float
    rationale: str = ""
    advisor: str = "unknown"


class Advisor(Protocol):
    name: str

    def advise(self, task: str, context: dict, options: list[str]) -> Advice:
        """Return one of `options`, or raise AdvisorError."""


def check_advice(advice: Advice, options: list[str]) -> Advice:
    """Allow-list and range checks applied to every advisor's answer."""
    if advice.choice not in options:
        raise AdvisorError(f"choice {advice.choice!r} is not one of the allowed options")
    if not 0.0 <= float(advice.confidence) <= 1.0:
        raise AdvisorError(f"confidence {advice.confidence!r} is out of range")
    return advice


class RuleAdvisor:
    """Wraps a deterministic function as an advisor (useful as a baseline)."""

    def __init__(self, fn: Callable[[str, dict, list[str]], tuple[str, float, str]], name: str = "rules"):
        self._fn = fn
        self.name = name

    def advise(self, task: str, context: dict, options: list[str]) -> Advice:
        choice, confidence, rationale = self._fn(task, context, options)
        return check_advice(Advice(choice, confidence, rationale, self.name), options)


class FailingAdvisor:
    """Always fails. Used to simulate a model outage."""

    name = "failing"

    def __init__(self, message: str = "simulated model outage"):
        self._message = message
        self.calls = 0

    def advise(self, task: str, context: dict, options: list[str]) -> Advice:
        self.calls += 1
        raise AdvisorError(self._message)


class ScriptedAdvisor:
    """Returns answers from a function of (task, context). For tests and simulation."""

    def __init__(self, fn: Callable[[str, dict], Optional[Advice]], name: str = "scripted"):
        self._fn = fn
        self.name = name

    def advise(self, task: str, context: dict, options: list[str]) -> Advice:
        advice = self._fn(task, context)
        if advice is None:
            raise AdvisorError("no advice")
        return check_advice(advice, options)
