"""Shared setup for the Lambda handlers. Configuration comes from environment variables."""

from __future__ import annotations

import json
import logging
import os

from aeris_smart.scenarios import DESTINATIONS, HOLDING

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# The AWS demo deploys every queue in one region. Residency labels come from
# the SMART configuration; in production, deploy each queue where its label says.
AWS_DESTINATIONS = [d for d in DESTINATIONS if d.encrypted] + [HOLDING]


def env_list(name: str) -> set[str]:
    return {item.strip() for item in os.environ.get(name, "").split(",") if item.strip()}


def queue_urls() -> dict[str, str]:
    return json.loads(os.environ["DESTINATION_QUEUE_URLS"])


def make_advisor():
    if os.environ.get("USE_MODEL", "false").lower() != "true":
        return None
    from aeris_smart.advisors.bedrock import BedrockAdvisor

    return BedrockAdvisor(os.environ.get("BEDROCK_MODEL_ID"), max_tokens=int(os.environ.get("MAX_TOKENS", "512")))


def sqs_records(event: dict):
    """Yield (record id, parsed body) for each SQS record; bad JSON yields (id, None)."""
    for record in event.get("Records", []):
        try:
            yield record["messageId"], json.loads(record["body"])
        except (KeyError, ValueError):
            yield record.get("messageId", "unknown"), None
