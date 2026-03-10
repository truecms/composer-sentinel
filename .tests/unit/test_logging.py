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


def test_build_pr_tables_uses_target_package_and_section_for_remediation_changes():
    tables = render_pr.build_pr_tables(
        resolved=[
            {
                "package": "phpunit/phpunit",
                "advisory_id": "GHSA-dev-0001",
                "from_version": "9.6.31",
                "to_version": "9.6.34",
                "severity": "high",
                "reported_at": "2026-02-02T00:00:00Z",
            }
        ],
        skipped=[],
        unknown=[],
        dependency_updates=[
            {
                "package": "phpunit/phpunit",
                "target_package": "drupal/core-dev",
                "section": "require-dev",
                # Advisory package versions (phpunit/phpunit).
                "from_version": "9.6.31",
                "to_version": "9.6.34",
                # Target package versions (drupal/core-dev).
                "target_from_version": "10.5.9",
                "target_to_version": "10.5.10",
                "packagist_url": "https://packagist.org/packages/phpunit/phpunit",
            }
        ],
    )

    assert "drupal/core-dev" in tables["parent_changes"]
    assert "require-dev" in tables["parent_changes"]
    assert "phpunit/phpunit |" not in tables["parent_changes"]
    # Target package versions should be displayed, not advisory package versions.
    assert "10.5.9" in tables["parent_changes"]
    assert "10.5.10" in tables["parent_changes"]
    assert "9.6.31" not in tables["parent_changes"]
    assert "9.6.34" not in tables["parent_changes"]

    section = render_pr.render_run_section(
        run_id="999",
        timestamp="2026-02-10T00:00:00Z",
        tables=tables,
    )

    assert "### Remediation Target Changes" in section
    assert "### Parent Version Changes" not in section
