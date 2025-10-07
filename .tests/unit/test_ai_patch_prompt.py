import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ai_patch_recovery.models.session import (  # noqa: E402
    AIPatchInvestigationSession,
    SessionStatus,
)
from ai_patch_recovery.prompt import (  # noqa: E402
    build_prompt_messages,
)


@pytest.fixture
def sample_session():
    return AIPatchInvestigationSession(
        session_id=uuid4(),
        composer_command="composer require drupal/core:^10",
        failure_signature="deadbeef",
        policy_context={
            "project_type": "drupal",
            "allow_major": False,
            "allowed_domains": ["drupal.org"],
        },
        status=SessionStatus.PENDING,
        retries_used=0,
        created_at=datetime(2025, 10, 7, 12, 0, tzinfo=timezone.utc),
        completed_at=None,
        summary_reference=None,
    )


@pytest.fixture
def failure_context(tmp_path):
    stderr_log = "Applying patch patches/drupal-123.patch failed: file not found"
    log_path = tmp_path / "sentinel-ai-log.jsonl"
    return {
        "stderr": stderr_log,
        "log_path": log_path,
        "policy_flags": {"allow_major": False},
    }


def test_prompt_contains_required_sections(sample_session, failure_context):
    messages = build_prompt_messages(
        session=sample_session,
        failure_transcript=failure_context["stderr"],
        investigation_log_path=failure_context["log_path"],
    )

    assert isinstance(messages, list)
    assert len(messages) >= 2

    system_message = messages[0]
    user_message = messages[1]

    assert system_message["role"] == "system"
    assert "Sentinel AI patch recovery assistant" in system_message["content"]

    content = user_message["content"]
    assert "## Context" in content
    assert sample_session.composer_command in content
    assert failure_context["stderr"] in content
    assert str(failure_context["log_path"]) in content

    assert "## Allowed Actions" in content
    assert "Update or remove Composer patches" in content
    assert "Respect major version guardrails" in content
    assert "Log every automated change" in content

    assert "## Prohibited Actions" in content
    assert "Do not expose credentials" in content
    assert "Do not upgrade to a new major version" in content

    assert "## Evidence Requirements" in content
    assert "List each external source consulted" in content
    assert "Record the investigation steps in sentinel-ai-log.jsonl" in content

    assert "## Output Schema" in content
    assert "Return valid JSON" in content
    assert "status" in content
    assert "composer_commands" in content


def test_prompt_mentions_logging_expectations(sample_session, failure_context):
    messages = build_prompt_messages(
        session=sample_session,
        failure_transcript=failure_context["stderr"],
        investigation_log_path=failure_context["log_path"],
    )

    user_content = messages[1]["content"]

    assert "Every change must be captured in the investigation log" in user_content
    assert "Provide concise rationale for the action summary" in user_content


def test_prompt_enforces_guardrails(sample_session, failure_context):
    messages = build_prompt_messages(
        session=sample_session,
        failure_transcript=failure_context["stderr"],
        investigation_log_path=failure_context["log_path"],
    )

    user_content = messages[1]["content"]

    assert "Do not suggest upgrades beyond the configured major version" in user_content
    assert "If remediation is unsafe, recommend manual follow-up" in user_content
