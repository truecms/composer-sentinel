"""Patch adjustment candidate placeholder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional
from uuid import UUID


@dataclass(eq=True)
class PatchAdjustmentCandidate:
    """Represents a proposed change to composer patches."""

    session_id: UUID
    original_patch_url: str
    replacement_patch_url: Optional[str]
    requires_major_change: bool
    verification_notes: str
    composer_commands: List[str]

    def to_dict(self) -> Dict[str, object]:
        return {
            "session_id": str(self.session_id),
            "original_patch_url": self.original_patch_url,
            "replacement_patch_url": self.replacement_patch_url,
            "requires_major_change": self.requires_major_change,
            "verification_notes": self.verification_notes,
            "composer_commands": list(self.composer_commands),
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "PatchAdjustmentCandidate":
        return cls(
            session_id=UUID(payload["session_id"]),
            original_patch_url=str(payload["original_patch_url"]),
            replacement_patch_url=payload.get("replacement_patch_url"),
            requires_major_change=bool(payload.get("requires_major_change", False)),
            verification_notes=str(payload.get("verification_notes", "")),
            composer_commands=list(payload.get("composer_commands", [])),
        )
