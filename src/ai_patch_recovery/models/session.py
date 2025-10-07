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


@dataclass
class AIPatchInvestigationSession:
    """Placeholder dataclass; real serialisation logic arrives in T013."""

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
        raise NotImplementedError("Session serialisation will be implemented in T013")

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "AIPatchInvestigationSession":
        raise NotImplementedError("Session deserialisation will be implemented in T013")
