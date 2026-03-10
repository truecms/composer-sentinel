import json
import subprocess
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "release-notes-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_dependency_release_notes_table_in_pr_body(tmp_path):
    env = {
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(FIXTURE), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)

    pr_tables = payload.get("pr_tables", {})
    assert "dependency_updates" not in pr_tables, pr_tables

    resolved_table = pr_tables.get("resolved", "")
    assert "| Package | Advisory | CVE | Version | Severity | Reported |" in resolved_table
    assert "symfony/http-foundation" in resolved_table
    assert "→" in resolved_table

    dependency_updates = payload.get("dependency_updates", [])
    assert dependency_updates, "Expected dependency metadata in payload"
    first_update = dependency_updates[0]
    assert first_update.get("packagist", {}).get("changelog") == "https://symfony.com/releases/6.3"
    assert first_update.get("target_package") == "symfony/http-foundation"
    assert first_update.get("section") == "require"

    pr_body_section = payload.get("pr_body_section", "")
    assert "### Remediation Target Changes" in pr_body_section
