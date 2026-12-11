import importlib
import json

import boto3
import pytest
from moto import mock_aws

from aeris_smart.aws import SqsTelemetry, SqsTransport
from aeris_smart.scenarios import DESTINATIONS
from aeris_smart.smart import TransportError

NAMES = ["us-east-primary", "us-west-secondary", "eu-central", "holding-us"]
PRIMARY = DESTINATIONS[0]


@pytest.fixture
def sqs(monkeypatch):
    with mock_aws():
        client = boto3.client("sqs", region_name="us-east-1")
        urls = {n: client.create_queue(QueueName=n)["QueueUrl"] for n in NAMES}
        review = client.create_queue(QueueName="review")["QueueUrl"]
        monkeypatch.setenv("DESTINATION_QUEUE_URLS", json.dumps(urls))
        monkeypatch.setenv("REVIEW_QUEUE_URL", review)
        monkeypatch.setenv("USE_MODEL", "false")
        yield client, urls, review


def count(client, url):
    return int(
        client.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])["Attributes"][
            "ApproximateNumberOfMessages"
        ]
    )


def sqs_event(*bodies):
    return {
        "Records": [
            {"messageId": f"r{i}", "body": json.dumps(b) if isinstance(b, dict) else b} for i, b in enumerate(bodies)
        ]
    }


def fresh(module):
    """Import a handler module and drop its cached router or pipeline."""
    mod = importlib.import_module(module)
    for cached in ("_router", "_pipeline"):
        if hasattr(mod, cached):
            setattr(mod, cached, None)
    return mod


def test_transport_and_telemetry(sqs):
    client, urls, _ = sqs
    SqsTransport(urls, client).send(PRIMARY, {"message_id": "m1"})
    reading = SqsTelemetry(urls, client, unhealthy={"eu-central"})(PRIMARY)
    assert reading.queue_depth == 1 and reading.healthy


def test_telemetry_is_cached(sqs):
    client, urls, _ = sqs
    now = {"t": 0.0}
    tel = SqsTelemetry(urls, client, cache_seconds=5, clock=lambda: now["t"])
    assert tel(PRIMARY).queue_depth == 0
    SqsTransport(urls, client).send(PRIMARY, {"message_id": "m1"})
    assert tel(PRIMARY).queue_depth == 0  # cached
    now["t"] = 6
    assert tel(PRIMARY).queue_depth == 1


def test_transport_without_url_fails(sqs):
    client, _, _ = sqs
    with pytest.raises(TransportError):
        SqsTransport({}, client).send(PRIMARY, {"message_id": "m1"})


def test_alerts_handler_routes_around_unhealthy_primary(sqs, monkeypatch):
    client, urls, _ = sqs
    monkeypatch.setenv("UNHEALTHY_DESTINATIONS", "us-east-primary")
    alerts = fresh("aws_handlers.alerts")
    result = alerts.handler(sqs_event({"message_id": "a1", "message_class": "fraud_alert"}, "not json"), None)
    assert result == {"batchItemFailures": [{"itemIdentifier": "r1"}]}
    assert count(client, urls["us-west-secondary"]) == 1 and count(client, urls["eu-central"]) == 0


def test_orders_handler_uses_alternate_workflow_and_smart(sqs, monkeypatch):
    client, urls, review = sqs
    monkeypatch.setenv("UNHEALTHY_SERVICES", "fulfillment_primary")
    monkeypatch.delenv("UNHEALTHY_DESTINATIONS", raising=False)
    orders = fresh("aws_handlers.orders")
    ok = {
        "event_id": "e1",
        "event_type": "order_created",
        "payload": {"order_id": "o1", "amount": 50, "fraud_score": 0.1},
    }
    risky = {
        "event_id": "e2",
        "event_type": "order_created",
        "payload": {"order_id": "o2", "amount": 5000, "fraud_score": 0.5},
    }
    result = orders.handler(sqs_event(ok, risky), None)
    assert result == {"batchItemFailures": []}
    assert count(client, urls["us-east-primary"]) == 1  # inventory command routed by SMART
    assert count(client, review) == 1  # high-value order sent to review
    pipeline = orders.get_pipeline()
    assert pipeline.audit.records[0].details["workflow"] == "fulfill_alternate_region"
