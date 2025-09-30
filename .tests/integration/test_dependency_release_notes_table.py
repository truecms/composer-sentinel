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
    assert "dependency_updates" in pr_tables, pr_tables

    table = pr_tables["dependency_updates"]
    assert "Release Notes" in table
    assert "https://symfony.com/releases/6.3" in table
    assert "symfony/http-foundation" in table
