import json
import subprocess
from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "policy-exclusion-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_policy_exclusions_are_documented_in_summary_and_pr_tables():
    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(FIXTURE), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)

    skipped = payload["summary"]["skipped"]
    assert skipped, "Expected skipped advisories to be present"
    entry = skipped[0]
    assert entry["justification"] == "Risk accepted until Q4"

    tables = payload.get("pr_tables", {})
    skipped_table = tables.get("skipped", "")
    assert "Risk accepted until Q4" in skipped_table
