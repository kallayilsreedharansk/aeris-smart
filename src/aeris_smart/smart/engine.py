"""SMART Adaptive Decision Engine.

Scores permitted, healthy candidates on reliability, service-level fit,
latency, cost and congestion, with weights set by business priority
(SMART-P2). Stability controls stop routes from flapping (SMART-P5):
hysteresis, a minimum dwell time per route and a limit on switches.
An optional advisor may choose among the top-scored candidates; its answer
is used only when confident, and the stability controls still apply.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from ..advisors.base import Advisor, AdvisorError
from .model import Destination, MessageContext, Telemetry

DEFAULT_WEIGHTS = {
    #           reliability  sla_fit  latency  cost   congestion
    "high": {"reliability": 0.35, "sla_fit": 0.45, "latency": 0.10, "cost": 0.02, "congestion": 0.08},
    "normal": {"reliability": 0.35, "sla_fit": 0.30, "latency": 0.10, "cost": 0.15, "congestion": 0.10},
    "low": {"reliability": 0.30, "sla_fit": 0.15, "latency": 0.05, "cost": 0.40, "congestion": 0.10},
}


@dataclass
class Selection:
    destination: Optional[Destination]
    confidence: float
    scores: dict[str, float]
    reason: str
    source: str = "optimizer"  # "optimizer" or "model"
    switched: bool = False


@dataclass
class _RouteState:
    current: Optional[str] = None
    since: float = 0.0
    switches: deque = field(default_factory=deque)


class AdaptiveDecisionEngine:
    def __init__(
        self,
        weights: Optional[dict[str, dict[str, float]]] = None,
        min_confidence: float = 0.005,
        min_score: float = 0.05,
        hysteresis: float = 0.05,
        min_dwell_s: float = 30.0,
        max_switches: int = 4,
        switch_window_s: float = 300.0,
        depth_cap: int = 1000,
        advisor: Optional[Advisor] = None,
        advisor_min_confidence: float = 0.7,
    ):
        self.weights = weights or DEFAULT_WEIGHTS
        self.min_confidence = min_confidence
        self.min_score = min_score
        self.hysteresis = hysteresis
        self.min_dwell_s = min_dwell_s
        self.max_switches = max_switches
        self.switch_window_s = switch_window_s
        self.depth_cap = depth_cap
        self.advisor = advisor
        self.advisor_min_confidence = advisor_min_confidence
        self._state: dict[str, _RouteState] = {}

    # --- scoring -----------------------------------------------------------------
    def score(self, ctx: MessageContext, dest: Destination, tel: Telemetry, max_cost: float) -> float:
        w = self.weights.get(ctx.priority, self.weights["normal"])
        expected_ms = tel.latency_ms + tel.consumer_lag_ms
        sla_fit = 1.0 if expected_ms <= ctx.sla_ms else max(0.0, 1.0 - (expected_ms - ctx.sla_ms) / ctx.sla_ms)
        latency = min(1.0, expected_ms / (2.0 * ctx.sla_ms))
        cost = dest.cost_per_message / max_cost if max_cost > 0 else 0.0
        congestion = min(1.0, tel.queue_depth / self.depth_cap)
        reliability = max(0.0, 1.0 - tel.error_rate)
        return round(
            w["reliability"] * reliability
            + w["sla_fit"] * sla_fit
            - w["latency"] * latency
            - w["cost"] * cost
            - w["congestion"] * congestion,
            4,
        )

    # --- selection ---------------------------------------------------------------
    def select(
        self, ctx: MessageContext, candidates: list[Destination], telemetry: dict[str, Telemetry], now: float
    ) -> Selection:
        if not candidates:
            return Selection(None, 0.0, {}, "no permitted, healthy candidate")
        max_cost = max(d.cost_per_message for d in candidates)
        scores = {d.name: self.score(ctx, d, telemetry[d.name], max_cost) for d in candidates}
        ranked = sorted(candidates, key=lambda d: scores[d.name], reverse=True)
        best = ranked[0]
        source = "optimizer"
        advice_confidence = None

        if self.advisor is not None and len(ranked) > 1:
            top = [d.name for d in ranked[:3]]
            try:
                advice = self.advisor.advise(
                    "Choose the route for this message",
                    {"priority": ctx.priority, "sla_ms": ctx.sla_ms, "scores": {n: scores[n] for n in top}},
                    top,
                )
                if advice.confidence >= self.advisor_min_confidence:
                    best = next(d for d in ranked if d.name == advice.choice)
                    source = "model"
                    advice_confidence = advice.confidence
            except AdvisorError:
                pass

        if scores[best.name] < self.min_score:
            return Selection(None, 0.0, scores, f"best score {scores[best.name]:.3f} is below {self.min_score}")
        runner_up = max((scores[d.name] for d in ranked if d.name != best.name), default=None)
        if advice_confidence is not None:
            confidence = advice_confidence
        else:
            confidence = 1.0 if runner_up is None else max(0.0, scores[best.name] - runner_up)

        state = self._state.setdefault(ctx.message_class, _RouteState())
        while state.switches and now - state.switches[0] > self.switch_window_s:
            state.switches.popleft()
        current = next((d for d in candidates if d.name == state.current), None)

        if current is not None and best.name != current.name:
            gain = scores[best.name] - scores[current.name]
            if gain < self.hysteresis:
                return Selection(
                    current, confidence, scores, f"kept {current.name}: gain {gain:.3f} below hysteresis", source
                )
            if now - state.since < self.min_dwell_s:
                return Selection(current, confidence, scores, f"kept {current.name}: minimum dwell time", source)
            if len(state.switches) >= self.max_switches:
                return Selection(current, confidence, scores, f"kept {current.name}: switch limit reached", source)

        if current is None and runner_up is not None and confidence < self.min_confidence:
            return Selection(None, confidence, scores, f"confidence {confidence:.3f} below {self.min_confidence}")

        switched = state.current is not None and state.current != best.name
        if state.current != best.name:
            if switched:
                state.switches.append(now)
            state.current, state.since = best.name, now
        reason = "highest score" if source == "optimizer" else "advisor choice among top candidates"
        return Selection(best, confidence, scores, reason, source, switched)
