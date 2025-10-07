"""Action summary snapshot placeholder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional
from uuid import UUID


@dataclass(eq=True)
class ActionSummarySnapshot:
    """Captured data used for rendering the GitHub Actions summary."""

    session_id: UUID
    ai_used: bool
    retry_result: str
    findings: Optional[List[str]]
    links: Optional[List[str]]
    manual_follow_up: Optional[List[str]]
    log_excerpt: Optional[str]

    def to_dict(self) -> Dict[str, object]:
        return {
            "session_id": str(self.session_id),
            "ai_used": self.ai_used,
            "retry_result": self.retry_result,
            "findings": list(self.findings or []),
            "links": list(self.links or []),
            "manual_follow_up": list(self.manual_follow_up or []),
            "log_excerpt": self.log_excerpt,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "ActionSummarySnapshot":
        return cls(
            session_id=UUID(payload["session_id"]),
            ai_used=bool(payload.get("ai_used", False)),
            retry_result=str(payload.get("retry_result", "")),
            findings=list(payload.get("findings", []) or []),
            links=list(payload.get("links", []) or []),
            manual_follow_up=list(payload.get("manual_follow_up", []) or []),
            log_excerpt=payload.get("log_excerpt"),
        )
