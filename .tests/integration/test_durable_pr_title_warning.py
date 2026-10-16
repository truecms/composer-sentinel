import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SENTINEL = ROOT / "src" / "sentinel.sh"
REQUEST = ROOT / ".tests" / "contract" / "fixtures" / "sentinel-request.json"


def test_non_sec_durable_pr_title_emits_warning_instead_of_crashing(tmp_path):
    payload = json.loads(REQUEST.read_text(encoding="utf-8"))
    payload["durable_pr"] = {
        "branch": "deps/legacy",
        "base": "main",
        "status": "updated",
        "title": "chore: legacy title",
    }
    request = tmp_path / "request.json"
    request.write_text(json.dumps(payload), encoding="utf-8")

    result = subprocess.run(
        ["bash", str(SENTINEL), "--request", str(request), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GITHUB_OUTPUT": str(tmp_path / "output")},
    )

    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout.strip().splitlines()[-1])
    assert any("`sec:` prefix" in warning for warning in response["warnings"])
