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
composer_json = workspace / "composer.json"
composer_lock = workspace / "composer.lock"
policy_input = os.environ.get("INPUT_POLICY_PATH", ".github/composer-sentinel.yml")
policy_path = (workspace / policy_input).resolve()

import hashlib

policy_hash = ""
if policy_path.exists():
    policy_hash = hashlib.sha256(policy_path.read_bytes()).hexdigest()
    print(f"::notice::Policy file detected at {policy_path}", file=sys.stderr, flush=True)
else:
    print(f"::warning::Policy file not found at {policy_path}; proceeding with defaults", file=sys.stderr, flush=True)

if composer_json.exists():
    json_hash = hashlib.sha256(composer_json.read_bytes()).hexdigest()
    print(f"::notice::composer.json located at {composer_json} (sha256 {json_hash[:12]}…)", file=sys.stderr, flush=True)
else:
    print("::warning::composer.json not found; composer audit will be skipped", file=sys.stderr, flush=True)

packages_versions = {}
if composer_lock.exists():
    try:
        lock_data = json.loads(composer_lock.read_text(encoding="utf-8"))
        for section in ("packages", "packages-dev"):
            for pkg in lock_data.get(section, []) or []:
                name = pkg.get("name")
                version = (pkg.get("version") or "").lstrip("v")
                if name:
                    packages_versions[name] = version
        lock_hash = hashlib.sha256(composer_lock.read_bytes()).hexdigest()
        print(f"::notice::composer.lock located at {composer_lock} (sha256 {lock_hash[:12]}…)", file=sys.stderr, flush=True)
    except json.JSONDecodeError as exc:
        print(f"::warning::Failed to parse composer.lock: {exc}", file=sys.stderr, flush=True)
else:
    print("::warning::composer.lock not found; version mapping unavailable", file=sys.stderr, flush=True)

run_id = os.environ.get("GITHUB_RUN_ID", "0")
repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
production_branch = os.environ.get("INPUT_PRODUCTION_BRANCH", "main")
allow_self_update = os.environ.get("INPUT_ALLOW_SELF_UPDATE", "false").lower() == "true"
renovate_mode = os.environ.get("INPUT_RENOVATE_GUARD_MODE", "off")

try:
    composer_version = subprocess.check_output(["composer", "--version"], text=True).strip()
except Exception:  # pragma: no cover
    composer_version = None
    print("::warning::Composer executable not available; audit skipped", file=sys.stderr, flush=True)

advisories_list = []
skipped_list = []
unknown_list = []

if composer_json.exists() and composer_version:
    try:
        completed = subprocess.run(
            ["composer", "audit", "--format=json", "--locked"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            check=False,
        )
        output = completed.stdout.strip()
        if output:
            audit_data = json.loads(output)
            advisories = audit_data.get("advisories", {}) or {}
            for package_name, entries in advisories.items():
                for entry in entries:
                    advisory_id = entry.get("advisoryId") or entry.get("cve") or "unknown-advisory"
                    severity = entry.get("severity") or "unknown"
                    current_version = packages_versions.get(package_name, "")
                    recommended = (
                        entry.get("patchedVersions")
                        or entry.get("fixVersion")
                        or entry.get("resolvedIn")
                        or entry.get("affectedVersions")
                        or ""
                    )
                    advisories_list.append(
                        {
                            "package": package_name,
                            "current_version": current_version,
                            "target_version": recommended,
                            "advisory_id": advisory_id,
                            "severity": severity,
                            "notes": entry.get("title") or entry.get("link") or "",
                        }
                    )
                    if severity == "unknown" or severity is None:
                        unknown_list.append(
                            {
                                "package": package_name,
                                "advisory_id": advisory_id,
                                "recommended_fix": recommended or "manual",
                                "notes": entry.get("title") or "Needs review",
                            }
                        )
        if completed.returncode not in (0, 1):
            print(
                f"::warning::composer audit exited with {completed.returncode}: {completed.stderr.strip()}",
                file=sys.stderr,
                flush=True,
            )
    except FileNotFoundError:
        print("::warning::Composer binary missing during audit", file=sys.stderr, flush=True)
    except json.JSONDecodeError as exc:
        print(f"::warning::Failed to parse composer audit output: {exc}", file=sys.stderr, flush=True)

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
        "advisories": advisories_list,
        "skipped": skipped_list,
        "unknown": unknown_list,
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
