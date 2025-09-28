import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"


def test_entrypoint_generates_request_when_missing(tmp_path):
    policy = tmp_path / ".github" / "composer-sentinel.yml"
    policy.parent.mkdir(parents=True)
    policy.write_text("mode:\n  strategy: require\n", encoding="utf-8")

    env = {
        **os.environ,
        "GITHUB_WORKSPACE": str(tmp_path),
        "GITHUB_REPOSITORY": "example/repo",
        "GITHUB_RUN_ID": "123",
        "INPUT_POLICY_PATH": ".github/composer-sentinel.yml",
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["pr"]["status"] == "unchanged"
    assert payload["summary"]["resolved"] == []
    assert payload["summary"]["annotations"]
