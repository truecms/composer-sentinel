import json
import subprocess
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "existing-pr-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_existing_durable_pr_causes_skip(tmp_path):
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

    assert payload["pr"]["status"] == "skipped-existing-pr"
    assert payload["summary"]["resolved"] == []
