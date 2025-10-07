"""Action summary snapshot placeholder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional
from uuid import UUID


@dataclass
class ActionSummarySnapshot:
    """Placeholder data container for summary rendering."""

    session_id: UUID
    ai_used: bool
    retry_result: str
    findings: Optional[List[str]]
    links: Optional[List[str]]
    manual_follow_up: Optional[List[str]]
    log_excerpt: Optional[str]

    def to_dict(self) -> Dict[str, Optional[str]]:
        raise NotImplementedError("ActionSummarySnapshot serialisation will be implemented in T016")

    @classmethod
    def from_dict(cls, payload: Dict[str, Optional[str]]) -> "ActionSummarySnapshot":
        raise NotImplementedError("ActionSummarySnapshot deserialisation will be implemented in T016")
