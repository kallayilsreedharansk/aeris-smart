"""Lambda handler: routes alert messages with SMART.

Triggered by the alerts ingest queue. Each message is routed to one of the
destination queues, or deferred to the holding queue, and a decision record is
written to the log (metadata only, never the message body).
"""

from __future__ import annotations

import logging

from aeris_smart.aws import SqsTelemetry, SqsTransport
from aeris_smart.records import AuditLog, json_log_sink
from aeris_smart.scenarios import build_router

from .common import AWS_DESTINATIONS, env_list, make_advisor, queue_urls, sqs_records

logger = logging.getLogger()

_router = None


def get_router():
    global _router
    if _router is None:
        urls = queue_urls()
        _router = build_router(
            SqsTelemetry(urls, unhealthy=env_list("UNHEALTHY_DESTINATIONS")),
            SqsTransport(urls),
            advisor=make_advisor(),
            audit=AuditLog(sink=json_log_sink),
            destinations=[d for d in AWS_DESTINATIONS if d.name != "holding-us"],
        )
    return _router


def handler(event, context):
    router = get_router()
    failures = []
    for record_id, message in sqs_records(event):
        if message is None:
            logger.error("Record %s is not valid JSON", record_id)
            failures.append({"itemIdentifier": record_id})
            continue
        decision = router.route(message)
        if decision.action in ("rejected",) or decision.record.outcome == "send_failed":
            failures.append({"itemIdentifier": record_id})
    return {"batchItemFailures": failures}
