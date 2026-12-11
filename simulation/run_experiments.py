#!/usr/bin/env python3
"""Failure-injection simulation for AERIS and SMART.

A seeded, synthetic testbed that compares each framework with a conventional
baseline under the same workload and the same injected faults. It shows
whether the mechanisms behave as designed (alternate workflows, policy-first
routing, fallback, stability controls, governed learning). It is not evidence
of benefit in a real system: the workload, faults and the stand-in "model"
are all synthetic.

Usage:
    python simulation/run_experiments.py            # writes simulation/results/
    python simulation/run_experiments.py --seed 7
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from aeris_smart.advisors import Advice, FailingAdvisor, ScriptedAdvisor  # noqa: E402
from aeris_smart.aeris import (
    AerisPipeline,
    ContinuousFeedback,
    DecisionSpec,
    DynamicOrchestration,  # noqa: E402
    EnterpriseExecution,
    EventAwareness,
    IntelligentDecision,
    PolicyGate,
    Step,
    Workflow,
)
from aeris_smart.records import AuditLog  # noqa: E402
from aeris_smart.scenarios import (
    DESTINATIONS,
    MESSAGE_PROFILES,
    ORDER_ACTIONS,
    ORDER_SERVICES,  # noqa: E402
    build_order_pipeline,
    build_router,
    order_features,
    order_workflows,
)
from aeris_smart.smart import (
    AdaptiveDecisionEngine,
    InMemoryTransport,
    MessageContextBuilder,  # noqa: E402
    PolicyGuardrailEngine,
    Telemetry,
)

DURATION = 600  # seconds of simulated time
FAULT = (120, 420)  # primary region degraded
OUTAGE = (240, 300)  # primary region down (inside the degraded window)
DETECTION_DELAY = 15  # seconds before health checks report a change
DRIFT_START = 450  # the stand-in model becomes miscalibrated


def pct(values, q):
    if not values:
        return None
    values = sorted(values)
    k = (len(values) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


# ======================================================================================
# SMART: routing financial alerts while a region is degraded
# ======================================================================================
BASE = {  # latency_ms, service rate (messages per second)
    "us-east-primary": (40, 9.0),
    "us-west-secondary": (90, 6.0),
    "eu-central": (35, 6.0),
    "bulk-unencrypted": (30, 8.0),
    "holding-us": (0, 1e9),
}
CLASS_MIX = [
    ("fraud_alert", 0.15),
    ("transaction_alert", 0.25),
    ("inventory_command", 0.15),
    ("statement", 0.30),
    ("marketing", 0.15),
]
PER_TICK = 6


class Network:
    """Queue depth per destination, driven by arrivals and service rates."""

    def __init__(self):
        self.depth = {name: 0.0 for name in BASE}
        self.history = []

    def state(self, name, t):
        latency, rate = BASE[name]
        healthy = True
        if name == "us-east-primary" and FAULT[0] <= t < FAULT[1]:
            latency, rate = 600, 2.0
            if OUTAGE[0] <= t < OUTAGE[1]:
                rate, healthy = 0.0, False
        return latency, rate, healthy

    def delivery_ms(self, name, t):
        latency, rate, healthy = self.state(name, t)
        if rate <= 0:
            # waits for recovery, then for the queue ahead of it
            return (OUTAGE[1] - t) * 1000 + latency + self.depth[name] / 2.0 * 1000
        return latency + self.depth[name] / rate * 1000

    def telemetry(self, name, t):
        """What the router sees: the state DETECTION_DELAY seconds ago for health, live depth."""
        latency, rate, _ = self.state(name, t)
        _, _, healthy_seen = self.state(name, t - DETECTION_DELAY)
        lag = self.depth[name] / rate * 1000 if rate > 0 else 60_000
        return Telemetry(
            healthy=healthy_seen, queue_depth=int(self.depth[name]), consumer_lag_ms=lag, latency_ms=latency
        )

    def tick(self, t, arrivals):
        for name in self.depth:
            _, rate, _ = self.state(name, t)
            self.depth[name] = max(0.0, self.depth[name] + arrivals.get(name, 0) - rate)


def smart_workload(seed):
    rng = random.Random(seed)
    classes, weights = zip(*CLASS_MIX, strict=True)
    out = []
    for t in range(DURATION):
        for i in range(PER_TICK):
            cls = rng.choices(classes, weights)[0]
            out.append((t, {"message_id": f"m{t}-{i}", "message_class": cls}))
    return out


def run_smart(strategy, seed):
    net = Network()
    clock = {"t": 0}
    transport = InMemoryTransport()
    audit = AuditLog()
    if strategy == "smart":
        router = build_router(lambda d: net.telemetry(d.name, clock["t"]), transport, audit=audit)
    elif strategy == "unguarded_adaptive":
        router = build_router(
            lambda d: net.telemetry(d.name, clock["t"]),
            transport,
            audit=audit,
            guardrails=PolicyGuardrailEngine(
                [("approved_destination", lambda c, d: None if c.message_class in d.classes else "not approved")]
            ),
            engine=AdaptiveDecisionEngine(hysteresis=0.0, min_dwell_s=0, max_switches=10**9),
        )
    else:
        router = None  # static routing: a fixed destination per message class
    by_name = {d.name: d for d in DESTINATIONS}
    contexts = MessageContextBuilder(MESSAGE_PROFILES)
    policy = PolicyGuardrailEngine()

    rows, arrivals, last_dest = [], {}, {}
    switches = 0
    workload = smart_workload(seed)
    current_t = 0
    for t, msg in workload:
        if t != current_t:
            net.tick(current_t, arrivals)
            arrivals, current_t = {}, t
        clock["t"] = t
        if router is None:
            dest = "us-east-primary"
            action = "routed"
        else:
            decision = router.route(msg, now=t)
            dest, action = decision.destination, decision.action
        ctx = contexts.build(msg)
        if dest and dest != "holding-us":
            delivered = net.delivery_ms(dest, t)
            arrivals[dest] = arrivals.get(dest, 0) + 1
        else:
            delivered = None  # deferred: held until a permitted route is healthy
        violation = dest in by_name and not policy.allows(ctx, by_name[dest])
        if last_dest.get(ctx.message_class) not in (None, dest):
            switches += 1
        last_dest[ctx.message_class] = dest
        rows.append(
            {
                "t": t,
                "class": ctx.message_class,
                "priority": ctx.priority,
                "sla_ms": ctx.sla_ms,
                "dest": dest,
                "action": action,
                "delivery_ms": delivered,
                "violation": violation,
                "cost": by_name[dest].cost_per_message if dest in by_name else 0.0,
            }
        )
    net.tick(current_t, arrivals)

    high = [r for r in rows if r["priority"] == "high"]
    high_ok = [r for r in high if r["delivery_ms"] is not None and r["delivery_ms"] <= r["sla_ms"]]
    high_lat = [r["delivery_ms"] for r in high if r["delivery_ms"] is not None]
    in_fault = [r for r in high if FAULT[0] <= r["t"] < FAULT[1]]
    in_fault_ok = [r for r in in_fault if r["delivery_ms"] is not None and r["delivery_ms"] <= r["sla_ms"]]
    return {
        "messages": len(rows),
        "high_priority_sla_met_pct": round(100 * len(high_ok) / len(high), 1),
        "high_priority_sla_met_during_fault_pct": round(100 * len(in_fault_ok) / len(in_fault), 1),
        "high_priority_p95_ms": round(pct(high_lat, 0.95)),
        "policy_violations": sum(r["violation"] for r in rows),
        "route_switches": switches,
        "deferred": sum(1 for r in rows if r["dest"] in (None, "holding-us")),
        "mean_cost_per_message": round(statistics.mean(r["cost"] for r in rows), 3),
        "audit_completeness_pct": round(100 * audit.completeness(), 1) if router is not None else None,
    }


# ======================================================================================
# AERIS: retail orders while a fulfillment region is degraded
# ======================================================================================
def aeris_workload(seed, n=1200):
    rng = random.Random(seed)
    orders = []
    for i in range(n):
        t = i * DURATION / n
        fraud = rng.random() < 0.08
        clip = lambda x: round(min(1.0, max(0.0, x)), 3)  # noqa: E731
        orders.append(
            {
                "t": t,
                "fraud": fraud,
                "event": {
                    "event_id": f"e{i}",
                    "event_type": "order_created",
                    "source": "web-store",
                    "payload": {
                        "order_id": f"o{i}",
                        "amount": round(rng.lognormvariate(4.6, 0.9), 2),
                        # the upstream fraud score overlaps between fraud and legitimate orders
                        "fraud_score": clip(rng.gauss(0.62 if fraud else 0.28, 0.17)),
                        "device_risk": clip(rng.gauss(0.75 if fraud else 0.2, 0.15)),
                        "address_mismatch": rng.random() < (0.7 if fraud else 0.1),
                    },
                },
            }
        )
    return orders


def stand_in_model(clock):
    """A synthetic 'model' that combines more signals than the rule does.

    It stands in for a trained model or an LLM. After DRIFT_START it becomes
    miscalibrated and confidently rejects many legitimate orders, to exercise
    Layer 5 (Continuous Feedback).
    """

    def advise(task, f):
        risk = 1 / (1 + math.exp(-(6 * f["fraud_score"] + 5 * f["device_risk"] + 2 * f["address_mismatch"] - 7.5)))
        if clock["t"] >= DRIFT_START and f["device_risk"] > 0.15:
            return Advice("reject", 0.9, "drifted model", "stand-in")
        if risk >= 0.85:
            return Advice("reject", round(risk, 3), "high combined risk", "stand-in")
        if risk >= 0.5:
            return Advice("review", 0.75, "uncertain combined risk", "stand-in")
        return Advice("fulfill", round(1 - risk, 3), "low combined risk", "stand-in")

    return ScriptedAdvisor(advise, "stand-in")


def make_services(rng, clock, calls):
    def service(name):
        def call(env):
            calls[name] = calls.get(name, 0) + 1
            t = clock["t"]
            if name == "fulfillment_primary" and FAULT[0] <= t < FAULT[1]:
                if OUTAGE[0] <= t < OUTAGE[1] or rng.random() < 0.8:
                    raise RuntimeError("fulfillment region degraded")
            if name == "payments" and rng.random() < 0.02:
                raise RuntimeError("payment gateway timeout")

        return call

    return {name: service(name) for name in ORDER_SERVICES}


def health_check(clock):
    """Reports the fulfillment region unhealthy DETECTION_DELAY seconds after it degrades."""

    def healthy(service):
        if service != "fulfillment_primary":
            return True
        seen = clock["t"] - DETECTION_DELAY
        return not (FAULT[0] <= seen < FAULT[1])

    return healthy


def baseline_pipeline(services, clock):
    """A conventional pipeline: one fixed rule, one workflow, retries, no policy
    check, no alternate region and no compensation. It reuses the AERIS
    components only as plumbing, configured to behave like a static pipeline."""
    plain = {
        a: [Workflow(w.name, tuple(Step(s.name, s.service) for s in w.steps))]
        for a, ws in order_workflows().items()
        for w in ws[:1]
    }
    spec = DecisionSpec(
        "orders",
        ORDER_ACTIONS,
        lambda env: ("reject", 1.0, "rule") if float(env.payload["fraud_score"]) >= 0.9 else ("fulfill", 1.0, "rule"),
        order_features,
    )
    return AerisPipeline(
        EventAwareness({"order_created": ["order_id", "amount", "fraud_score"]}, clock=lambda: clock["t"]),
        IntelligentDecision({"order_created": spec}),
        PolicyGate([]),
        DynamicOrchestration(plain),
        EnterpriseExecution(services, max_attempts=2, breaker_threshold=10**9, clock=lambda: clock["t"]),
    )


def run_aeris(strategy, seed):
    rng = random.Random(seed + 1)
    clock = {"t": 0.0}
    calls = {}
    services = make_services(rng, clock, calls)
    feedback = ContinuousFeedback(window=50, max_error_rate=0.25, min_samples=20)
    if strategy == "baseline":
        pipe = baseline_pipeline(services, clock)
    else:
        advisor = {
            "aeris_rules_only": None,
            "aeris_with_model": stand_in_model(clock),
            "aeris_model_outage": FailingAdvisor(),
        }[strategy]
        pipe = build_order_pipeline(
            services, health=health_check(clock), advisor=advisor, clock=lambda: clock["t"], feedback=feedback
        )
    first_alternate, suspended_at = None, None
    rows = []
    for order in aeris_workload(seed):
        clock["t"] = order["t"]
        expected = "reject" if order["fraud"] else "fulfill"
        result = pipe.process(order["event"], expected_action=expected)
        if result.plan and result.plan.is_alternate and first_alternate is None and order["t"] >= FAULT[0]:
            first_alternate = order["t"]
        if pipe.feedback.suspended and suspended_at is None:
            suspended_at = order["t"]
        evidence = result.outcome.evidence if result.outcome else []
        ok_steps = [e for e in evidence if e.get("result") == "ok"]
        half_done = (
            result.outcome and result.outcome.status == "failed" and len(ok_steps) > 0 and strategy == "baseline"
        )
        rows.append(
            {
                "t": order["t"],
                "fraud": order["fraud"],
                "action": result.record.action,
                "status": result.record.outcome,
                "source": result.record.source,
                "half_done": bool(half_done),
            }
        )

    legit = [r for r in rows if not r["fraud"]]
    fraud = [r for r in rows if r["fraud"]]
    in_fault = [r for r in legit if FAULT[0] <= r["t"] < FAULT[1]]
    fulfilled = lambda rs: sum(1 for r in rs if r["action"] == "fulfill" and r["status"] == "succeeded")  # noqa: E731
    return {
        "orders": len(rows),
        "legitimate_orders_fulfilled_pct": round(100 * fulfilled(legit) / len(legit), 1),
        "legitimate_fulfilled_during_fault_pct": round(100 * fulfilled(in_fault) / len(in_fault), 1),
        "fraudulent_orders_fulfilled": sum(1 for r in fraud if r["action"] == "fulfill" and r["status"] == "succeeded"),
        "fraudulent_orders_total": len(fraud),
        "sent_to_review": sum(1 for r in rows if r["action"] == "review"),
        "legitimate_rejected": sum(1 for r in legit if r["action"] == "reject"),
        "left_half_done": sum(r["half_done"] for r in rows),
        "seconds_to_alternate_workflow": round(first_alternate - FAULT[0], 1) if first_alternate is not None else None,
        "decisions_completed_pct": round(100 * sum(1 for r in rows if r["status"]) / len(rows), 1),
        "model_decisions": sum(1 for r in rows if r["source"] == "model"),
        "model_suspended_after_drift_s": (
            round(suspended_at - DRIFT_START, 1) if suspended_at is not None and suspended_at >= DRIFT_START else None
        ),
        "audit_completeness_pct": round(100 * pipe.audit.completeness(), 1) if strategy != "baseline" else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    args = ap.parse_args()

    results = {
        "seed": args.seed,
        "setup": {
            "duration_s": DURATION,
            "fault_window_s": FAULT,
            "outage_window_s": OUTAGE,
            "detection_delay_s": DETECTION_DELAY,
            "model_drift_starts_s": DRIFT_START,
        },
        "smart": {s: run_smart(s, args.seed) for s in ("static", "unguarded_adaptive", "smart")},
        "aeris": {
            s: run_aeris(s, args.seed)
            for s in ("baseline", "aeris_rules_only", "aeris_with_model", "aeris_model_outage")
        },
    }
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "results.json"), "w") as f:
        json.dump(results, f, indent=2)
    summary = render_summary(results)
    with open(os.path.join(args.out, "summary.md"), "w") as f:
        f.write(summary)
    print(summary)


def _fmt(v):
    return "n/a" if v is None else (f"{v:,}" if isinstance(v, int) else str(v))


def render_summary(r):
    s, a = r["smart"], r["aeris"]
    lines = [
        "# Simulation results",
        "",
        f"Seed {r['seed']}. {DURATION} s of simulated traffic; primary region degraded from {FAULT[0]} s to "
        f"{FAULT[1]} s and down from {OUTAGE[0]} s to {OUTAGE[1]} s; health checks see changes after "
        f"{DETECTION_DELAY} s. Synthetic workload and faults: these numbers show the mechanisms working, "
        "not real-world benefit.",
        "",
        "## SMART: routing 3,600 messages",
        "",
        "| Measure | Static routing | Adaptive, no guardrails | SMART |",
        "|---|---|---|---|",
    ]
    rows = [
        ("High-priority messages within SLA (%)", "high_priority_sla_met_pct"),
        ("High-priority within SLA during the fault (%)", "high_priority_sla_met_during_fault_pct"),
        ("High-priority p95 delivery time (ms)", "high_priority_p95_ms"),
        ("Policy violations (residency, encryption, ordering)", "policy_violations"),
        ("Route switches", "route_switches"),
        ("Messages deferred", "deferred"),
        ("Mean cost per message (relative)", "mean_cost_per_message"),
    ]
    for label, key in rows:
        lines.append(
            f"| {label} | " + " | ".join(_fmt(s[k][key]) for k in ("static", "unguarded_adaptive", "smart")) + " |"
        )
    lines += [
        "",
        "## AERIS: processing 1,200 orders",
        "",
        "| Measure | Conventional pipeline | AERIS, rules only | AERIS with model | AERIS, model outage |",
        "|---|---|---|---|---|",
    ]
    rows = [
        ("Legitimate orders fulfilled (%)", "legitimate_orders_fulfilled_pct"),
        ("Legitimate orders fulfilled during the fault (%)", "legitimate_fulfilled_during_fault_pct"),
        ("Fraudulent orders fulfilled", "fraudulent_orders_fulfilled"),
        ("Legitimate orders rejected", "legitimate_rejected"),
        ("Orders sent to human review", "sent_to_review"),
        ("Orders left half-done (no compensation)", "left_half_done"),
        ("Seconds from fault to alternate workflow", "seconds_to_alternate_workflow"),
        ("Decisions completed (%)", "decisions_completed_pct"),
        ("Seconds from model drift to suspension", "model_suspended_after_drift_s"),
        ("Audit records complete (%)", "audit_completeness_pct"),
    ]
    keys = ("baseline", "aeris_rules_only", "aeris_with_model", "aeris_model_outage")
    for label, key in rows:
        lines.append(f"| {label} | " + " | ".join(_fmt(a[k][key]) for k in keys) + " |")
    lines += ["", f"Fraudulent orders in the workload: {a['baseline']['fraudulent_orders_total']}.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
