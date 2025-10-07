"""Investigation step model placeholders."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import UUID


class InvestigationAction(str, Enum):
    """Actions performed during an investigation."""

    COLLECT_CONTEXT = "collect-context"
    SEARCH = "search"
    FETCH_URL = "fetch-url"
    EVALUATE_PATCH = "evaluate-patch"
    APPLY_CHANGE = "apply-change"
    RETRY_COMPOSER = "retry-composer"
    ABORT = "abort"
    RATE_LIMIT = "rate-limit"
    SUMMARY = "summary"


class InvestigationOutcome(str, Enum):
    """Outcome of a single investigation step."""

    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


@dataclass
class InvestigationStep:
    """Placeholder dataclass for upcoming serialisation helpers."""

    session_id: UUID
    timestamp: datetime
    action: InvestigationAction
    outcome: InvestigationOutcome
    input_excerpt: str
    details: str
    sources: Optional[List[str]]
    file_changes: Optional[List[Dict[str, Any]]]
    error_code: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        raise NotImplementedError("InvestigationStep serialisation will be implemented in T014")

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "InvestigationStep":
        raise NotImplementedError("InvestigationStep deserialisation will be implemented in T014")
