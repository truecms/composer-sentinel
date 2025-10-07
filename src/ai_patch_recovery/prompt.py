"""Prompt construction utilities for the Sentinel AI patch assistant."""

from __future__ import annotations

import json
from textwrap import dedent
from typing import Dict, List, Sequence

from .models.session import AIPatchInvestigationSession


def build_prompt_messages(
    session: AIPatchInvestigationSession,
    failure_transcript: str,
    investigation_log_path,
) -> List[Dict[str, str]]:
    """Compose OpenAI chat messages guiding the AI investigation."""

    log_path_str = str(investigation_log_path)
    policy_context = _render_policy_context(session.policy_context)

    system_message = {
        "role": "system",
        "content": (
            "You are the Sentinel AI patch recovery assistant. "
            "Investigate Composer patch failures, gather verifiable evidence, "
            "and propose safe remediation steps while keeping the Sentinel workflow green."
        ),
    }

    user_content = dedent(
        f"""
        ## Context
        - Session ID: {session.session_id}
        - Composer command: {session.composer_command}
        - Failure signature: {session.failure_signature}
        - Investigation log path: {log_path_str}
        - Policy context: {policy_context}

        Failure transcript:
        ```
        {failure_transcript.strip()}
        ```

        ## Allowed Actions
        - Update or remove Composer patches when evidence supports the change.
        - Respect major version guardrails derived from policy settings.
        - Log every automated change with rationale and sources consulted.

        ## Prohibited Actions
        - Do not expose credentials or secrets in any output.
        - Do not upgrade to a new major version or relax policy guardrails.
        - Do not suggest upgrades beyond the configured major version.

        ## Evidence Requirements
        - List each external source consulted with working URLs.
        - Record the investigation steps in sentinel-ai-log.jsonl so humans can audit.
        - Every change must be captured in the investigation log with timestamps.
        - Provide concise rationale for the action summary that Sentinel will publish.

        ## Guardrails and Outcomes
        - If remediation is unsafe, recommend manual follow-up instructions.
        - Honour the allow_major flag exactly as supplied.
        - If OpenAI calls fail repeatedly, stop automation and note the failure.

        ## Output Schema
        Return valid JSON with the following fields:
        {{
            "status": "<retried-success|manual-needed|skipped-no-key|error>",
            "composer_commands": ["<composer command>", "..."],
            "summary_bullets": ["<key finding>", "..."],
            "manual_follow_up": ["<action>", "..."],
            "sources": ["<url>", "..."],
            "log_entries": ["<log excerpt>", "..."]
        }}
        """
    ).strip()

    messages: List[Dict[str, str]] = [
        system_message,
        {"role": "user", "content": user_content},
    ]
    return messages


def _render_policy_context(policy_context: Dict[str, object]) -> str:
    """Render the policy context as stable JSON for the prompt."""

    if not policy_context:
        return "None supplied"

    def _serialise(value):
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            return list(value)
        return value

    normalised = {key: _serialise(value) for key, value in sorted(policy_context.items())}
    return json.dumps(normalised, sort_keys=True)
