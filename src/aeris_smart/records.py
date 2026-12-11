"""Decision records shared by AERIS and SMART.

AERIS-P2 (Explainable Decision Records) and SMART-P3 (Explainable Selection):
every consequential decision keeps enough to reconstruct why it was made.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Fields a record must have for the audit trail to count as complete.
REQUIRED_FIELDS = ("inputs", "proposal", "source", "confidence", "policy_result", "action", "outcome")


@dataclass
class DecisionRecord:
    """One consequential decision, from inputs to outcome."""

    framework: str  # "AERIS" or "SMART"
    subject_id: str  # event or message id
    inputs: dict = field(default_factory=dict)
    proposal: Optional[str] = None  # what the decision layer proposed
    source: Optional[str] = None  # "model", "rules" or "fallback"
    confidence: Optional[float] = None
    rationale: Optional[str] = None
    policy_result: Optional[dict] = None
    action: Optional[str] = None  # what was actually done
    outcome: Optional[str] = None
    details: dict = field(default_factory=dict)
    record_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    timestamp: float = field(default_factory=time.time)

    def is_complete(self) -> bool:
        return all(getattr(self, name) not in (None, {}, "") for name in REQUIRED_FIELDS)

    def to_dict(self) -> dict:
        return asdict(self)


class AuditLog:
    """Append-only store of decision records.

    The in-memory list is enough for tests and simulation. Pass a sink to also
    write each record somewhere durable (for example, structured log lines).
    Records hold decision metadata, never message bodies.
    """

    def __init__(self, sink=None):
        self._records: list[DecisionRecord] = []
        self._sink = sink

    def append(self, record: DecisionRecord) -> DecisionRecord:
        self._records.append(record)
        if self._sink is not None:
            self._sink(record)
        return record

    @property
    def records(self) -> list[DecisionRecord]:
        return list(self._records)

    def completeness(self) -> float:
        if not self._records:
            return 0.0
        return sum(r.is_complete() for r in self._records) / len(self._records)


def json_log_sink(record: DecisionRecord) -> None:
    """Write a record as one JSON log line (for CloudWatch or any log store)."""
    logger.info(json.dumps({"decision_record": record.to_dict()}, default=str))


def summarize(value: Any, limit: int = 120) -> Any:
    """Shorten long strings before they go into a record."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "..."
    return value
