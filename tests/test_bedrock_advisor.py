from unittest.mock import MagicMock

import pytest

from aeris_smart.advisors import AdvisorError
from aeris_smart.advisors.bedrock import BedrockAdvisor


def reply(*blocks):
    client = MagicMock()
    client.converse.return_value = {"output": {"message": {"content": list(blocks)}}}
    return client


OPTIONS = ["fulfill", "review", "reject"]


def test_reads_text_after_other_blocks():
    client = reply(
        {"reasoningContent": {"reasoningText": {"text": "..."}}},
        {"text": '{"choice": "review", "confidence": 0.8, "rationale": "unclear"}'},
    )
    advice = BedrockAdvisor("m", client=client).advise("t", {"a": 1}, OPTIONS)
    assert advice.choice == "review" and advice.confidence == 0.8


def test_sends_only_given_context_and_limits():
    client = reply({"text": '{"choice": "fulfill", "confidence": 0.9}'})
    BedrockAdvisor("m", client=client, max_tokens=256).advise("t", {"amount": 10}, OPTIONS)
    kwargs = client.converse.call_args.kwargs
    assert kwargs["inferenceConfig"]["maxTokens"] == 256
    assert '"amount": 10' in kwargs["messages"][0]["content"][0]["text"]


@pytest.mark.parametrize(
    "blocks",
    [
        [{"reasoningContent": {}}],  # no text block
        [{"text": "I think fulfill"}],  # no JSON
        [{"text": '{"choice": "refund", "confidence": 0.9}'}],  # not an allowed option
        [{"text": '{"choice": "fulfill", "confidence": 7}'}],  # confidence out of range
        [{"text": '{"confidence": 0.9}'}],  # missing choice
    ],
)
def test_unusable_replies_raise(blocks):
    with pytest.raises(AdvisorError):
        BedrockAdvisor("m", client=reply(*blocks)).advise("t", {}, OPTIONS)


def test_call_failure_raises():
    client = MagicMock()
    client.converse.side_effect = RuntimeError("throttled")
    with pytest.raises(AdvisorError):
        BedrockAdvisor("m", client=client).advise("t", {}, OPTIONS)
