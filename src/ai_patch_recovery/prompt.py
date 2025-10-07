"""Prompt construction placeholder for the Sentinel AI patch assistant."""

from __future__ import annotations

from typing import List

from .models.session import AIPatchInvestigationSession


def build_prompt_messages(
    session: AIPatchInvestigationSession,
    failure_transcript: str,
    investigation_log_path,
) -> List[dict]:
    """Return the OpenAI chat messages required for the investigation.

    The concrete implementation is delivered in task T018.  The placeholder
    keeps the import surface stable while unit tests remain in a controlled red
    state.
    """

    raise NotImplementedError("Prompt generation will be implemented in T018")
