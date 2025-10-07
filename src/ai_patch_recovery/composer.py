"""Composer execution guardrails placeholder."""

from __future__ import annotations

from typing import List

from .models.candidate import PatchAdjustmentCandidate


class GuardrailViolation(RuntimeError):
    """Raised when automated remediation would breach policy restrictions."""


def build_composer_command_sequence(
    original_command: str,
    candidate: PatchAdjustmentCandidate,
    allow_major: bool,
) -> List[str]:
    """Assemble the composer commands required for remediation.

    The real implementation enforces guardrails and composes the retry
    sequence; this placeholder simply preserves the API surface for the unit
    tests added during T010.
    """

    raise NotImplementedError("Composer command orchestration will be implemented in T020")
