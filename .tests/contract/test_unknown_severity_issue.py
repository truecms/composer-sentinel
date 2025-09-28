import json
import subprocess
from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "unknown-severity-request.json"
SCRIPT = Path(__file__).resolve().parents[2] / "src" / "null_severity_issue.sh"


def test_unknown_severity_issue_contract():
    result = subprocess.run(
        [str(SCRIPT), "render", "--request", str(FIXTURE)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)

    assert payload["title"].startswith("composer-sentinel: advisories with unknown severity"), payload["title"]
    assert {"security", "priority: high", "composer-sentinel:unknown-severity"}.issubset(set(payload["labels"]))

    assert payload["assignees"] == ["secops"]

    body = payload["body"]
    assert f"Sentinel Run {payload['run_id']}" in body
    assert "| Package | Advisory |" in body
    assert "Pending upstream patch" in body

    first_item = payload["items"][0]
    assert first_item["package"] == "vendor/package-a"
    assert first_item["advisory_id"] == "GHSA-aaaa-bbbb-cccc"
    assert first_item["recommended"] == "1.0.1"
