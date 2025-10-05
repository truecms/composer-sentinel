import json
import os
import subprocess
from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "unknown-severity-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_unknown_severity_escalation_creates_consolidated_issue(tmp_path):
    summary_path = tmp_path / "summary.md"
    env = {
        **os.environ,
        "GITHUB_STEP_SUMMARY": str(summary_path),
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

    rollup = payload["unknown_severity"]
    assert rollup["issue_number"]
    assert len(rollup["items"]) == 1

    warning_messages = payload["warnings"]
    assert any("unknown severity" in message.lower() for message in warning_messages)

    summary_text = summary_path.read_text(encoding="utf-8")
    assert "### Manual Review Required" in summary_text
    assert "vendor/legacy-lib: GHSA-1111-2222-3333" in summary_text
    assert "recommended manual" in summary_text
