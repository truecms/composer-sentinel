import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"
MINIMAL_POLICY = (
    "mode:\n  strategy: require\n"
    "runtime:\n  php:\n    version: '8.3'\n"
    "production:\n  branch: main\n"
)


def test_entrypoint_generates_request_when_missing(tmp_path):
    policy = tmp_path / ".github" / "composer-sentinel-settings.yml"
    policy.parent.mkdir(parents=True)
    policy.write_text(MINIMAL_POLICY, encoding="utf-8")

    env = {
        **os.environ,
        "GITHUB_WORKSPACE": str(tmp_path),
        "GITHUB_REPOSITORY": "example/repo",
        "GITHUB_RUN_ID": "123",
        "INPUT_POLICY_PATH": ".github/composer-sentinel-settings.yml",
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


def test_entrypoint_legacy_policy_fallback(tmp_path):
    legacy_policy = tmp_path / ".github" / "composer-sentinel.yml"
    legacy_policy.parent.mkdir(parents=True)
    legacy_policy.write_text(MINIMAL_POLICY, encoding="utf-8")

    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"INPUT_POLICY_PATH", "INPUT_POLICY-PATH"}
    }
    env.update(
        {
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_REPOSITORY": "example/repo",
            "GITHUB_RUN_ID": "456",
        }
    )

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
