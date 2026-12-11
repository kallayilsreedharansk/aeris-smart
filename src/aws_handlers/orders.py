"""Lambda handler: processes order events with AERIS, and routes the resulting
inventory command with SMART (the two frameworks used together).

Triggered by the orders ingest queue. The business services in this demo are
stubs that succeed, except those listed in UNHEALTHY_SERVICES (fault
injection): those fail and are reported unhealthy. Replace the stubs with
calls to real services. Orders sent to review go to the review queue.
"""

from __future__ import annotations

import json
import logging
import os

from aeris_smart.aws import SqsTelemetry, SqsTransport
from aeris_smart.records import AuditLog, json_log_sink
from aeris_smart.scenarios import ORDER_SERVICES, build_order_pipeline, build_router

from .common import AWS_DESTINATIONS, env_list, make_advisor, queue_urls, sqs_records

logger = logging.getLogger()

_pipeline = None


def _build():
    urls = queue_urls()
    unhealthy = env_list("UNHEALTHY_SERVICES")
    router = build_router(
        SqsTelemetry(urls, unhealthy=env_list("UNHEALTHY_DESTINATIONS")),
        SqsTransport(urls),
        audit=AuditLog(sink=json_log_sink),
        destinations=[d for d in AWS_DESTINATIONS if d.name != "holding-us"],
    )
    review = SqsTransport({"review": os.environ["REVIEW_QUEUE_URL"]})

    def stub(name):
        def call(envelope):
            if name in unhealthy:
                raise RuntimeError(f"{name} is unavailable (fault injection)")

        return call

    def dispatch_command(envelope):
        command = {
            "message_id": f"cmd-{envelope.event_id}",
            "message_class": "inventory_command",
            "order_id": envelope.payload.get("order_id"),
        }
        decision = router.route(command)
        if decision.destination is None or decision.record.outcome != "delivered_to_transport":
            raise RuntimeError(f"inventory command not delivered: {decision.action}")

    def queue_for_review(envelope):
        from aeris_smart.smart import Destination

        review.send(
            Destination("review", "", "US"),
            {"event_id": envelope.event_id, "order_id": envelope.payload.get("order_id")},
        )

    services = {name: stub(name) for name in ORDER_SERVICES}
    services["dispatch_command"] = dispatch_command
    services["review_queue"] = queue_for_review
    return build_order_pipeline(
        services, health=lambda s: s not in unhealthy, advisor=make_advisor(), audit=AuditLog(sink=json_log_sink)
    )


def get_pipeline():
    global _pipeline
    if _pipeline is None:
        _pipeline = _build()
    return _pipeline


def handler(event, context):
    pipeline = get_pipeline()
    failures = []
    for record_id, body in sqs_records(event):
        if body is None:
            logger.error("Record %s is not valid JSON", record_id)
            failures.append({"itemIdentifier": record_id})
            continue
        result = pipeline.process(body)
        logger.info(
            json.dumps(
                {"event_id": result.record.subject_id, "action": result.record.action, "outcome": result.record.outcome}
            )
        )
        if result.record.outcome in ("failed",):
            failures.append({"itemIdentifier": record_id})
    return {"batchItemFailures": failures}
