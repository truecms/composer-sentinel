#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
HOST_SRC_DIR="${SCRIPT_DIR}/src"
CONTAINER_SRC_DIR="/workspace/src"

resolve_script() {
  local name="$1"
  local host_path="${HOST_SRC_DIR}/${name}.sh"
  local container_path="${CONTAINER_SRC_DIR}/${name}.sh"

  if [[ -x "${container_path}" ]]; then
    echo "${container_path}"
    return
  fi

  if [[ -x "${host_path}" ]]; then
    echo "${host_path}"
    return
  fi

  echo "::error::Unable to locate ${name}.sh in ${container_path} or ${host_path}" >&2
  exit 70
}

has_flag() {
  local flag="$1"
  shift || true
  while [[ $# -gt 0 ]]; do
    if [[ "$1" == "${flag}" ]]; then
      return 0
    fi
    shift
  done
  return 1
}

create_sentinel_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

output_path = Path(os.environ.get("SENTINEL_REQUEST_PATH"))
workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
policy_input = os.environ.get("INPUT_POLICY_PATH", ".github/composer-sentinel.yml")
policy_path = (workspace / policy_input).resolve()
policy_hash = ""
if policy_path.exists():
    import hashlib
    policy_hash = hashlib.sha256(policy_path.read_bytes()).hexdigest()

run_id = os.environ.get("GITHUB_RUN_ID", "0")
repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
production_branch = os.environ.get("INPUT_PRODUCTION_BRANCH", "main")
allow_self_update = os.environ.get("INPUT_ALLOW_SELF_UPDATE", "false").lower() == "true"
renovate_mode = os.environ.get("INPUT_RENOVATE_GUARD_MODE", "off")

try:
    composer_version = subprocess.check_output(["composer", "--version"], text=True).strip()
except Exception:  # pragma: no cover
    composer_version = None

if not (workspace / "composer.json").exists():
    print("::notice::composer.json not found; generating empty audit payload", file=sys.stderr, flush=True)

payload = {
    "repo": repo,
    "run_id": run_id,
    "timestamp": datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat(),
    "production_branch": production_branch,
    "policy_path": str(policy_path),
    "policy_hash": policy_hash,
    "allow_self_update": allow_self_update,
    "composer_version": composer_version,
    "composer_audit": {
        "advisories": [],
        "skipped": [],
        "unknown": [],
    },
    "sync": {"status": "clean"},
    "renovate_guard_mode": renovate_mode,
    "renovate_signals": {},
}

output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

create_automerge_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import json
import os
from pathlib import Path

output_path = Path(os.environ.get("AUTOMERGE_REQUEST_PATH"))
repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
run_id = os.environ.get("GITHUB_RUN_ID", "0")

payload = {
    "repo": repo,
    "run_id": run_id,
    "pr_number": 0,
    "merge_method": "merge",
    "required_checks": [],
    "checks_ok": False,
    "allow_merge": False,
}

output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

main() {
  if [[ $# -lt 1 ]]; then
    echo "::error::Missing command. Expected 'sentinel' or 'automerge'." >&2
    exit 64
  fi

  local command="$1"
  shift || true

  case "${command}" in
    sentinel)
      if ! has_flag "--request" "$@"; then
        local req="/tmp/sentinel-request.json"
        export SENTINEL_REQUEST_PATH="${req}"
        create_sentinel_request "${req}"
        set -- --request "${req}" "$@"
      fi
      exec "$(resolve_script "sentinel")" "$@"
      ;;
    automerge)
      if ! has_flag "--request" "$@"; then
        local req="/tmp/automerge-request.json"
        export AUTOMERGE_REQUEST_PATH="${req}"
        create_automerge_request "${req}"
        set -- --request "${req}" "$@"
      fi
      exec "$(resolve_script "automerge")" "$@"
      ;;
    *)
      echo "::error::Unknown command '${command}'. Supported commands: sentinel, automerge." >&2
      exit 64
      ;;
  esac
}

main "$@"
