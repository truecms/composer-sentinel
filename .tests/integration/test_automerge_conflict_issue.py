import json
import os
import subprocess
from pathlib import Path

ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"

REQUEST = {
    "repo": "truecms/example",
    "run_id": "555",
    "pr_number": 77,
    "branch_name": "deps/security",
    "allow_merge": True,
    "force_merge": True,
}


def test_automerge_conflict_issues_are_reported(tmp_path):
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(REQUEST), encoding="utf-8")

    env = {
        **os.environ,
        "AUTOMERGE_TEST_MODE": "conflict",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "automerge", "--request", str(request_path), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["result"] == "skipped"
    assert payload["reason"] == "Simulated merge conflict"
    assert "conflict_issue" in payload
