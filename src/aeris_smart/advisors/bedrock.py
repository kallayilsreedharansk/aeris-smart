"""Amazon Bedrock advisor (optional; needs boto3 and AWS credentials).

Uses the Converse API, so any Bedrock text model works. The reply must be a
JSON object naming one of the allowed options; anything else raises
AdvisorError and the caller falls back to rules. Only the fields listed in
`context` are sent: callers should pass decision features, not raw payloads.
"""

from __future__ import annotations

import json
import os
import re

from .base import Advice, AdvisorError, check_advice

PROMPT = """You are advising an automated system. Choose exactly one option.

Task: {task}
Context (JSON): {context}
Allowed options: {options}

Reply with only a JSON object:
{{"choice": "<one allowed option>", "confidence": <number from 0 to 1>, "rationale": "<one short sentence>"}}
"""


def _first_text(response: dict) -> str:
    for block in response.get("output", {}).get("message", {}).get("content", []):
        if "text" in block:
            return block["text"]
    raise AdvisorError("model reply has no text block")


class BedrockAdvisor:
    name = "bedrock"

    def __init__(self, model_id: str | None = None, client=None, max_tokens: int = 512):
        self.model_id = model_id or os.environ.get("BEDROCK_MODEL_ID", "anthropic.claude-3-haiku-20240307-v1:0")
        if client is None:
            import boto3  # imported lazily so the core runs without boto3
            from botocore.config import Config

            client = boto3.client(
                "bedrock-runtime",
                config=Config(connect_timeout=3, read_timeout=10, retries={"max_attempts": 1}),
            )
        self._client = client
        self.max_tokens = max_tokens

    def advise(self, task: str, context: dict, options: list[str]) -> Advice:
        prompt = PROMPT.format(task=task, context=json.dumps(context, default=str), options=", ".join(options))
        try:
            response = self._client.converse(
                modelId=self.model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": self.max_tokens, "temperature": 0},
            )
        except Exception as exc:  # noqa: BLE001 - any failure means "no advice"
            raise AdvisorError(f"model call failed: {exc}") from exc
        text = _first_text(response)
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise AdvisorError("model reply has no JSON object")
        try:
            data = json.loads(match.group(0))
            advice = Advice(str(data["choice"]), float(data["confidence"]), str(data.get("rationale", "")), self.name)
        except (ValueError, KeyError, TypeError) as exc:
            raise AdvisorError(f"model reply is not usable: {exc}") from exc
        return check_advice(advice, options)
