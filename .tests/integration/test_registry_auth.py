import json
import os
import subprocess
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "vulnerable-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_registry_auth_attempts_login(tmp_path):
    request_path = tmp_path / "request.json"
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    request_path.write_text(json.dumps(payload), encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker_calls = tmp_path / "docker-calls"

    docker = bin_dir / "docker"
    docker.write_text(
        """#!/usr/bin/env bash
if [[ "$1" == "login" ]]; then
  printf '%s\n' "$@" > "${DOCKER_CALLS}"
  exit 0
fi
exit 0
""".strip().replace("${DOCKER_CALLS}", str(docker_calls)),
        encoding="utf-8",
    )
    docker.chmod(0o755)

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
        "SENTINEL_DOCKER_REGISTRY": "ghcr.io",
        "SENTINEL_DOCKER_USERNAME": "bot-user",
        "SENTINEL_DOCKER_PASSWORD": "s3cr3t",
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(request_path), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert docker_calls.exists(), result.stderr
    call = docker_calls.read_text(encoding="utf-8")
    assert "login" in call
    assert "ghcr.io" in call
