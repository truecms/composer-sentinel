import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import render_pr  # noqa: E402


def test_render_run_section_includes_annotations_and_warnings():
    tables = {
        "resolved": "| A | B |\n|---|---|\n| pkg | GHSA-123 |",
        "skipped": "| A | B |\n|---|---|\n| pkg | policy |",
        "unknown": "| A | B |\n|---|---|\n| pkg | notes |",
    }

    section = render_pr.render_run_section(
        run_id="123",
        timestamp="2025-09-27T12:00:00Z",
        tables=tables,
        annotations=["Branch rebased from main"],
        warnings=["Unknown severity advisories detected"],
    )

    assert "## Sentinel Run 123 (2025-09-27T12:00:00Z)" in section
    assert "### Annotations" in section
    assert "Branch rebased from main" in section
    assert "### Warnings" in section
    assert "Unknown severity advisories detected" in section


def test_append_run_section_preserves_existing_history():
    existing = "## Previous Run\n- note"
    new_section = "## Sentinel Run 999 (2025-09-27T13:00:00Z)"

    combined = render_pr.append_run_section(existing, new_section)

    assert combined.startswith(existing)
    assert combined.strip().endswith(new_section)
    assert combined.count("##") == 2


def test_build_pr_tables_returns_empty_sections_when_no_entries():
    tables = render_pr.build_pr_tables([], [], [])

    assert tables["resolved"] == ""
    assert tables["skipped"] == ""
    assert tables["unknown"] == ""

    section = render_pr.render_run_section(
        run_id="123",
        timestamp="2025-10-05T00:00:00Z",
        tables=tables,
    )

    # When no advisory data exists the run section should only contain the header.
    assert section.strip() == "## Sentinel Run 123 (2025-10-05T00:00:00Z)"


def test_render_run_section_includes_ai_investigation_details():
    tables = {
        "resolved": "",
        "skipped": "",
        "unknown": "",
    }

    ai_summary = {
        "log_path": "/tmp/sentinel-ai-log.jsonl",
        "sessions": [
            {
                "status": "retried-success",
                "composer_command": "composer install",
                "session_id": "123e4567-e89b-12d3-a456-426614174000",
                "retries_used": 1,
                "ai_used": True,
                "failure_signature": "abc123",
                "summary_markdown": "## AI Patch Recovery: Success\n- Applied new patch",
            }
        ],
    }

    section = render_pr.render_run_section(
        run_id="999",
        timestamp="2025-10-07T12:34:56Z",
        tables=tables,
        ai_summary=ai_summary,
    )

    assert "### AI Investigation" in section
    assert "composer install" in section
    assert "Applied new patch" in section
