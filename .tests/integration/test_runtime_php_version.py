import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "vulnerable-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_runtime_php_version_respected(tmp_path):
    if shutil.which("php") is None:
        pytest.skip("Skipping runtime PHP version test: php binary not available in environment")

    policy_path = tmp_path / "policy.yml"
    policy_path.write_text(
        """
mode:
  strategy: require
  max_bump: patch
runtime:
  php:
    version: 8.3
""".strip(),
        encoding="utf-8",
    )

    request_path = tmp_path / "request.json"
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["policy_path"] = str(policy_path)
    request_path.write_text(json.dumps(payload), encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    chosen_path = tmp_path / "chosen-php"

    update_alternatives = bin_dir / "update-alternatives"
    update_alternatives.write_text(
        """#!/usr/bin/env bash
if [[ "$1" == "--list" && "$2" == "php" ]]; then
  echo "/opt/php8.2"
  echo "/opt/php8.3"
  exit 0
fi
if [[ "$1" == "--set" && "$2" == "php" ]]; then
  echo "$3" > "${CHOSEN_PATH}"
  exit 0
fi
exit 0
""".strip().replace("${CHOSEN_PATH}", str(chosen_path)),
        encoding="utf-8",
    )
    update_alternatives.chmod(0o755)

    composer = bin_dir / "composer"
    composer.write_text(
        """#!/usr/bin/env bash
if [[ "$1" == "--version" ]]; then
  echo "Composer version 2.8.0"
  exit 0
fi
if [[ "$1" == "audit" ]]; then
  printf '{"advisories": []}'
  exit 0
fi
if [[ "$1" == "show" ]]; then
  printf '{"versions": ["6.3.4"]}'
  exit 0
fi
if [[ "$1" == "update" ]]; then
  exit 0
fi
if [[ "$1" == "require" ]]; then
  exit 0
fi
exit 0
""",
        encoding="utf-8",
    )
    composer.chmod(0o755)

    env = {
        **os.environ,
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(request_path), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr

    assert chosen_path.exists(), result.stderr
    selected = chosen_path.read_text(encoding="utf-8").strip()
    assert selected.endswith("php8.3"), selected

    payload_out = json.loads(result.stdout)
    runtime_info = payload_out.get("runtime", {})
    assert runtime_info.get("requested") == "8.3"
