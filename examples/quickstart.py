#!/usr/bin/env python3
"""AERIS and SMART together, in memory, in about a second.

An order event goes through the five AERIS layers. The approved workflow emits
an inventory command, which SMART routes. Then the primary fulfillment region
fails, and both frameworks work around it. Every decision is printed from its
record.

Run from the repository root:  python examples/quickstart.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from aeris_smart.records import AuditLog  # noqa: E402
from aeris_smart.scenarios import ORDER_SERVICES, build_order_pipeline, build_router  # noqa: E402
from aeris_smart.smart import InMemoryTransport, Telemetry  # noqa: E402

# --- live state of the (simulated) world ---------------------------------------------
down: set[str] = set()
telemetry = {
    "us-east-primary": Telemetry(latency_ms=40),
    "us-west-secondary": Telemetry(latency_ms=90),
    "eu-central": Telemetry(latency_ms=30),
    "bulk-unencrypted": Telemetry(latency_ms=30),
}

# --- SMART router for messages the order workflow emits --------------------------------
transport = InMemoryTransport()
smart_audit = AuditLog()
router = build_router(lambda d: telemetry[d.name], transport, audit=smart_audit)


def dispatch_command(envelope):
    router.route({"message_id": f"cmd-{envelope.event_id}", "message_class": "inventory_command"})


def service(name):
    def call(envelope):
        if name in down:
            raise RuntimeError(f"{name} is down")

    return call


services = {name: service(name) for name in ORDER_SERVICES}
services["dispatch_command"] = dispatch_command

# --- AERIS pipeline (rules only; pass advisor=BedrockAdvisor() to add a model) --------
pipeline = build_order_pipeline(services, health=lambda s: s not in down)


def order(n, amount, fraud_score):
    return {
        "event_id": f"e{n}",
        "event_type": "order_created",
        "source": "web-store",
        "payload": {"order_id": f"o{n}", "amount": amount, "fraud_score": fraud_score},
    }


def show(result):
    r = result.record
    print(
        f"  AERIS {r.subject_id}: proposed {r.proposal} ({r.source}, confidence {r.confidence}), "
        f"policy -> {r.action}, workflow {r.details['workflow']}, outcome {r.outcome}"
    )
    if not r.policy_result["approved"]:
        print(f"         policy: {r.policy_result['reasons'][0]}")


print("1. Normal operation")
show(pipeline.process(order(1, 120.0, 0.10)))
show(pipeline.process(order(2, 4800.0, 0.45)))
show(pipeline.process(order(3, 90.0, 0.95)))

print("\n2. The primary fulfillment region and its message queue fail")
down.add("fulfillment_primary")
telemetry["us-east-primary"] = Telemetry(healthy=False)
show(pipeline.process(order(4, 75.0, 0.05)))

print("\n3. SMART decisions for the inventory commands")
for r in smart_audit.records:
    excluded = ", ".join(f"{k} ({v})" for k, v in r.policy_result["excluded"].items())
    print(f"  SMART {r.subject_id}: -> {r.action} ({r.rationale}); excluded: {excluded}")

print(f"\nAudit trail complete: AERIS {pipeline.audit.completeness():.0%}, SMART {smart_audit.completeness():.0%}")
