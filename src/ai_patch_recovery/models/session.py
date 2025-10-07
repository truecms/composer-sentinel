"""Session model placeholders for AI patch recovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional
from uuid import UUID


class SessionStatus(str, Enum):
    """Lifecycle states for an AI patch investigation session."""

    PENDING = "pending"
    RETRIED_SUCCESS = "retried-success"
    MANUAL_NEEDED = "manual-needed"
    SKIPPED_NO_KEY = "skipped-no-key"
    SKIPPED_POLICY = "skipped-policy"


def _isoformat_or_none(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
    if value is None:
        return None
    normalised = value.replace("Z", "+00:00")
    return datetime.fromisoformat(normalised)


@dataclass(eq=True)
class AIPatchInvestigationSession:
    """Dataclass representing an AI patch investigation session."""

    session_id: UUID
    composer_command: str
    failure_signature: str
    policy_context: Dict[str, Any]
    status: SessionStatus
    retries_used: int
    created_at: datetime
    completed_at: Optional[datetime]
    summary_reference: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "composer_command": self.composer_command,
            "failure_signature": self.failure_signature,
            "policy_context": self.policy_context,
            "status": self.status.value,
            "retries_used": self.retries_used,
            "created_at": _isoformat_or_none(self.created_at),
            "completed_at": _isoformat_or_none(self.completed_at),
            "summary_reference": self.summary_reference,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "AIPatchInvestigationSession":
        return cls(
            session_id=UUID(payload["session_id"]),
            composer_command=payload["composer_command"],
            failure_signature=payload["failure_signature"],
            policy_context=dict(payload.get("policy_context", {})),
            status=SessionStatus(payload["status"]),
            retries_used=int(payload.get("retries_used", 0)),
            created_at=_parse_datetime(payload.get("created_at")),
            completed_at=_parse_datetime(payload.get("completed_at")),
            summary_reference=payload.get("summary_reference"),
        )

    def mark_retried_success(
        self,
        retries_used: int,
        completed_at: Optional[datetime] = None,
    ) -> None:
        self.status = SessionStatus.RETRIED_SUCCESS
        self.retries_used = retries_used
        self.completed_at = completed_at

    def mark_manual_needed(
        self,
        retries_used: int,
        completed_at: Optional[datetime] = None,
    ) -> None:
        self.status = SessionStatus.MANUAL_NEEDED
        self.retries_used = retries_used
        self.completed_at = completed_at

    def mark_skipped_no_key(self, completed_at: Optional[datetime] = None) -> None:
        self.status = SessionStatus.SKIPPED_NO_KEY
        self.completed_at = completed_at

    def mark_skipped_policy(self, completed_at: Optional[datetime] = None) -> None:
        self.status = SessionStatus.SKIPPED_POLICY
        self.completed_at = completed_at
