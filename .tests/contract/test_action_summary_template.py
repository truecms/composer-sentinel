import sys
from pathlib import Path
from uuid import uuid4

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ai_patch_recovery.summary import (  # noqa: E402
    SUMMARY_TEMPLATE_PATH,
    render_action_summary,
)


CONTRACT_TEMPLATE_PATH = (
    REPO_ROOT
    / "specs"
    / "003-i-need-to"
    / "contracts"
    / "action-summary-template.md"
)


def build_session(status: str = "retried-success", retries_used: int = 1):
    return {
        "session_id": str(uuid4()),
        "composer_command": "composer require drupal/core:^10",
        "failure_signature": "abcd1234",
        "status": status,
        "retries_used": retries_used,
    }


def build_snapshot(ai_used: bool = True):
    return {
        "session_id": str(uuid4()),
        "ai_used": ai_used,
        "retry_result": "succeeded",
        "findings": [
            "Confirmed upstream patch was merged",
            "Removed legacy patch from composer.json",
        ],
        "links": [
            "https://www.drupal.org/project/drupal/issues/123",
        ],
        "manual_follow_up": [],
        "log_excerpt": "See entries #1-3 for evidence.",
    }


def build_investigation_steps():
    return [
        {
            "action": "search",
            "outcome": "success",
            "details": "Found Drupal.org issue confirming merge status.",
            "sources": ["https://www.drupal.org/project/drupal/issues/123"],
            "file_changes": [],
        },
        {
            "action": "apply-change",
            "outcome": "success",
            "details": "Removed merged patch entry from composer.json.",
            "sources": [],
            "file_changes": [
                {
                    "path": "composer.json",
                    "change_type": "modify",
                    "description": "Removed outdated Drupal patch.",
                }
            ],
        },
    ]


def test_summary_template_path_matches_contract():
    assert Path(SUMMARY_TEMPLATE_PATH).resolve() == CONTRACT_TEMPLATE_PATH.resolve()


def test_render_action_summary_matches_contract_structure(tmp_path):
    session = build_session()
    snapshot = build_snapshot()
    steps = build_investigation_steps()
    log_path = tmp_path / "sentinel-ai-log.jsonl"
    log_path.write_text("{}\n")

    summary_markdown = render_action_summary(
        session=session,
        snapshot=snapshot,
        investigation_steps=steps,
        log_path=log_path,
    )

    headline = "## AI Patch Recovery: Success"
    assert headline in summary_markdown

    expected_sections = [
        "## AI Patch Recovery: Success",
        "### Run Context",
        "### Automated Actions",
        "### Evidence Links",
        "### File Adjustments",
        "### Follow-up Guidance",
        "### Log Reference",
    ]
    section_positions = [summary_markdown.index(section) for section in expected_sections]
    assert section_positions == sorted(section_positions), "Sections are out of order"

    assert "composer require drupal/core:^10" in summary_markdown
    assert "abcd1234" in summary_markdown
    assert "Retries Used" in summary_markdown

    assert "- Confirmed upstream patch was merged" in summary_markdown
    assert "- Removed legacy patch from composer.json" in summary_markdown

    assert "| Source | Purpose |" in summary_markdown
    assert "https://www.drupal.org/project/drupal/issues/123" in summary_markdown
    assert "Log Reference" in summary_markdown
    assert str(log_path) in summary_markdown

    follow_up_section = summary_markdown.split("### Follow-up Guidance", 1)[1]
    assert "None" in follow_up_section

    # When manual follow-up is required, ensure placeholder is replaced
    snapshot_manual = build_snapshot()
    snapshot_manual["retry_result"] = "failed"
    snapshot_manual["manual_follow_up"] = ["Review patch compatibility manually."]

    summary_manual = render_action_summary(
        session={**session, "status": "manual-needed"},
        snapshot=snapshot_manual,
        investigation_steps=steps,
        log_path=log_path,
    )

    manual_section = summary_manual.split("### Follow-up Guidance", 1)[1]
    assert "Review patch compatibility manually." in manual_section

    with pytest.raises(ValueError):
        render_action_summary(
            session={**session, "status": "manual-needed"},
            snapshot={**snapshot_manual, "manual_follow_up": []},
            investigation_steps=steps,
            log_path=log_path,
        )
