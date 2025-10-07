"""Patch adjustment candidate placeholder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional
from uuid import UUID


@dataclass
class PatchAdjustmentCandidate:
    """Placeholder structure for AI patch recommendations."""

    session_id: UUID
    original_patch_url: str
    replacement_patch_url: Optional[str]
    requires_major_change: bool
    verification_notes: str
    composer_commands: List[str]

    def to_dict(self) -> Dict[str, str]:
        raise NotImplementedError("PatchAdjustmentCandidate serialisation arrives with T015")

    @classmethod
    def from_dict(cls, payload: Dict[str, str]) -> "PatchAdjustmentCandidate":
        raise NotImplementedError("PatchAdjustmentCandidate deserialisation arrives with T015")
