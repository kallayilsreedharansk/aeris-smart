"""Amazon SQS adapters for SMART (optional; needs boto3).

SqsTransport is a SMART Transport Adapter. SqsTelemetry is a Telemetry
Collector source that reads queue depth from SQS. Destination names map to
queue URLs; the destination's residency and encryption are declared in the
SMART configuration and should match where and how each queue is deployed.
"""

from __future__ import annotations

import json
import time
from typing import Iterable, Optional

from .smart.model import Destination, Telemetry
from .smart.transport import TransportError


def _client(client):
    if client is not None:
        return client
    import boto3

    return boto3.client("sqs")


class SqsTransport:
    def __init__(self, queue_urls: dict[str, str], client=None):
        self.queue_urls = queue_urls
        self.client = _client(client)

    def send(self, destination: Destination, message: dict) -> str:
        url = self.queue_urls.get(destination.name)
        if not url:
            raise TransportError(f"no queue URL configured for {destination.name}")
        kwargs = {"QueueUrl": url, "MessageBody": json.dumps(message, default=str)}
        if url.endswith(".fifo"):
            kwargs["MessageGroupId"] = str(message.get("ordering_key") or message.get("message_class", "default"))
            kwargs["MessageDeduplicationId"] = str(message.get("message_id"))
        try:
            return self.client.send_message(**kwargs)["MessageId"]
        except Exception as exc:  # noqa: BLE001 - surfaced as a transport failure
            raise TransportError(f"send to {destination.name} failed: {exc}") from exc


class SqsTelemetry:
    """Reads queue depth from SQS.

    base_latency_ms and drain_rate (messages per second) are per-destination
    estimates used to turn depth into expected delay. Destinations listed in
    `unhealthy` are reported unhealthy, which is how faults are injected in the
    AWS deployment. Readings are cached for `cache_seconds` to limit API calls.
    """

    def __init__(
        self,
        queue_urls: dict[str, str],
        client=None,
        base_latency_ms: Optional[dict[str, float]] = None,
        drain_rate: Optional[dict[str, float]] = None,
        unhealthy: Iterable[str] = (),
        cache_seconds: float = 5.0,
        clock=time.monotonic,
    ):
        self.queue_urls = queue_urls
        self.client = _client(client)
        self.base_latency_ms = base_latency_ms or {}
        self.drain_rate = drain_rate or {}
        self.unhealthy = set(unhealthy)
        self.cache_seconds = cache_seconds
        self.clock = clock
        self._cache: dict[str, tuple[float, int]] = {}

    def _depth(self, name: str) -> int:
        cached = self._cache.get(name)
        if cached and self.clock() - cached[0] < self.cache_seconds:
            return cached[1]
        url = self.queue_urls[name]  # KeyError: unknown telemetry
        attrs = self.client.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])[
            "Attributes"
        ]
        depth = int(attrs.get("ApproximateNumberOfMessages", 0))
        self._cache[name] = (self.clock(), depth)
        return depth

    def __call__(self, destination: Destination) -> Telemetry:
        depth = self._depth(destination.name)
        rate = self.drain_rate.get(destination.name, 10.0)
        return Telemetry(
            healthy=destination.name not in self.unhealthy,
            queue_depth=depth,
            consumer_lag_ms=depth / rate * 1000 if rate > 0 else 60_000.0,
            latency_ms=self.base_latency_ms.get(destination.name, 50.0),
        )
