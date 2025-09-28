import json
import subprocess
from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "vulnerable-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_durable_pr_flow_updates_branch_and_summary(tmp_path):
    env = {
        **dict(),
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

    assert payload["pr"]["branch"].startswith("security/"), payload["pr"]
    assert payload["pr"]["status"] == "updated"
    assert payload["summary"]["resolved"], "Expected at least one resolved advisory"
    first_resolved = payload["summary"]["resolved"][0]
    assert first_resolved["advisory_id"].startswith("GHSA-"), first_resolved

    annotations = payload["summary"].get("annotations", [])
    assert any("rebase" in item.lower() for item in annotations)

    pr_tables = payload.get("pr_tables", {})
    assert "resolved" in pr_tables
    assert "unknown" in pr_tables
    assert "skipped" in pr_tables
