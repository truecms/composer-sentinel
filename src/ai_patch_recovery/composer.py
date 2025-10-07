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
    """Assemble the composer commands required for remediation."""

    original_command = original_command.strip()
    if not original_command:
        raise ValueError("original_command must be a non-empty composer command")

    if candidate.requires_major_change and not allow_major:
        raise GuardrailViolation(
            "Automated remediation would require a major version change, which is "
            "disallowed by policy."
        )

    commands: List[str] = []

    for command in candidate.composer_commands:
        normalised = command.strip()
        if not normalised:
            continue
        if not normalised.startswith("composer "):
            raise GuardrailViolation(
                f"Generated command must invoke composer, got: {normalised}"
            )
        commands.append(normalised)

    commands.append(original_command)
    return commands
