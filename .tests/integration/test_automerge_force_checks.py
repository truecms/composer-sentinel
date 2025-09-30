import json
import os
import subprocess
from pathlib import Path

AUTOMERGE = Path(__file__).resolve().parents[2] / "entrypoint.sh"
REQUEST = {
    "repo": "truecms/example",
    "run_id": "321",
    "pr_number": 42,
    "branch_name": "deps/security",
    "allow_merge": True,
    "force_merge": True,
    "required_checks": ["ci/test"],
    "checks_ok": False,
    "token": "dummy",
}


def test_force_merge_still_requires_checks(tmp_path):
    request_path = tmp_path / "automerge-request.json"
    request_path.write_text(json.dumps(REQUEST), encoding="utf-8")

    env = {
        **os.environ,
        "AUTOMERGE_TEST_MODE": "1",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }

    result = subprocess.run(
        [str(AUTOMERGE), "automerge", "--request", str(request_path), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["result"] == "skipped"
    assert "checks" in payload["reason"].lower()
