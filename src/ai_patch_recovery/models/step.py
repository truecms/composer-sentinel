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


def _isoformat(timestamp: datetime) -> str:
    return timestamp.isoformat()


def _parse_timestamp(raw: str) -> datetime:
    normalised = raw.replace("Z", "+00:00")
    return datetime.fromisoformat(normalised)


@dataclass(eq=True)
class InvestigationStep:
    """Represents a single action performed during an investigation."""

    session_id: UUID
    timestamp: datetime
    action: InvestigationAction
    outcome: InvestigationOutcome
    input_excerpt: str
    details: str
    sources: Optional[List[str]] = None
    file_changes: Optional[List[Dict[str, Any]]] = None
    error_code: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "timestamp": _isoformat(self.timestamp),
            "action": self.action.value,
            "outcome": self.outcome.value,
            "input_excerpt": self.input_excerpt,
            "details": self.details,
            "sources": list(self.sources or []),
            "file_changes": list(self.file_changes or []),
            "error_code": self.error_code,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "InvestigationStep":
        sources = payload.get("sources") or []
        file_changes = payload.get("file_changes") or []

        return cls(
            session_id=UUID(payload["session_id"]),
            timestamp=_parse_timestamp(payload["timestamp"]),
            action=InvestigationAction(payload["action"]),
            outcome=InvestigationOutcome(payload["outcome"]),
            input_excerpt=payload.get("input_excerpt", ""),
            details=payload.get("details", ""),
            sources=list(sources),
            file_changes=list(file_changes),
            error_code=payload.get("error_code"),
        )
