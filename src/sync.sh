#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE' >&2
Usage: sync --request <path> [--output json]

Required flags:
  --request   Path to JSON payload describing the sync context

Optional flags:
  --output    Only "json" is supported (default: json)

The command fast-forwards the durable PR base branch from the production branch
when possible. It exits 0 whether or not a fast-forward was performed; failures
to push due to missing credentials will exit non-zero.
USAGE
}

REQUEST=""
OUTPUT_FORMAT="json"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --request)
      if [[ $# -lt 2 ]]; then
        echo "::error::Missing value for --request" >&2
        usage
        exit 64
      fi
      REQUEST="$2"
      shift 2
      ;;
    --output)
      if [[ $# -lt 2 ]]; then
        echo "::error::Missing value for --output" >&2
        usage
        exit 64
      fi
      OUTPUT_FORMAT="$2"
      shift 2
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    --*)
      echo "::warning::Unknown flag '$1' ignored" >&2
      shift
      ;;
    *)
      echo "::warning::Ignoring positional argument '$1'" >&2
      shift
      ;;
  esac
done

if [[ -z "${REQUEST}" ]]; then
  echo "::error::Missing --request payload" >&2
  usage
  exit 64
fi

if [[ ! -f "${REQUEST}" ]]; then
  echo "::error::Request file '${REQUEST}' not found" >&2
  exit 66
fi

python3 - "${REQUEST}" <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

if len(sys.argv) < 2:
    print("::error::Missing request path for sync", file=sys.stderr)
    sys.exit(64)

request_path = Path(sys.argv[1])
try:
    payload: Dict[str, Any] = json.loads(request_path.read_text(encoding="utf-8"))
except json.JSONDecodeError as exc:
    print(f"::error::Failed to parse request JSON: {exc}", file=sys.stderr)
    sys.exit(65)

repo = payload.get("repo") or os.environ.get("GITHUB_REPOSITORY", "")
if not repo:
    print("::error::GITHUB_REPOSITORY is required", file=sys.stderr)
    sys.exit(64)

workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
production_branch = (payload.get("production_branch") or "main").strip()
pr_base = (payload.get("pr_base") or production_branch).strip()

git_actor: Dict[str, Any] = payload.get("git_actor") or {}
token_secret = git_actor.get("token_secret") or "COMPOSER_SENTINEL_TOKEN"
token_value = os.environ.get(token_secret) or os.environ.get("GITHUB_TOKEN")

def run(cmd, *, check=False, capture_output=False):
    return subprocess.run(
        cmd,
        cwd=str(workspace),
        check=check,
        capture_output=capture_output,
        text=True,
    )

def notice(msg: str) -> None:
    print(f"::notice::{msg}", file=sys.stderr, flush=True)

def warning(msg: str) -> None:
    print(f"::warning::{msg}", file=sys.stderr, flush=True)

def error(msg: str) -> None:
    print(f"::error::{msg}", file=sys.stderr, flush=True)

if pr_base == production_branch:
    notice("pr.base equals production.branch; nothing to sync")
    sys.exit(0)

if not (workspace / ".git").exists():
    error("Workspace is not a git repository; cannot perform sync")
    sys.exit(67)

# Ensure durable base branch exists upstream before attempting to sync
remote_branch = run(
    ["git", "ls-remote", "--heads", "origin", pr_base],
    capture_output=True,
)
if remote_branch.returncode != 0:
    details = remote_branch.stderr or remote_branch.stdout or "ls-remote failed"
    error(
        f"Failed to query origin for durable base '{pr_base}': {details.strip()}"
    )
    sys.exit(69)

if not (remote_branch.stdout or "").strip():
    warning(
        f"Durable base branch '{pr_base}' not found on origin; skipping fast-forward"
    )
    sys.exit(0)

# Fetch both branches now that we know the base exists
run(["git", "fetch", "--prune", "origin", pr_base, production_branch], check=True)

# Determine if fast-forward is possible
is_ancestor = subprocess.run(
    ["git", "merge-base", "--is-ancestor", f"origin/{pr_base}", f"origin/{production_branch}"],
    cwd=str(workspace),
)

if is_ancestor.returncode != 0:
    warning(
        f"Cannot fast-forward '{pr_base}' from '{production_branch}' (not a descendant); skipping"
    )
    sys.exit(0)

# Prepare local branch and attempt ff-only merge
run(["git", "checkout", "-B", pr_base, f"origin/{pr_base}"], check=True)
merge = run(["git", "merge", "--ff-only", f"origin/{production_branch}"])
if merge.returncode != 0:
    warning("Fast-forward merge failed; branch may have diverged. Skipping push.")
    sys.exit(0)

# Configure identity if provided
name = os.environ.get("SENTINEL_GIT_NAME", "Composer Sentinel")
email = os.environ.get("SENTINEL_GIT_EMAIL", "security-bot@truecms.invalid")
run(["git", "config", "user.name", name], check=True)
run(["git", "config", "user.email", email], check=True)

if not token_value:
    error(
        "Missing push token (COMPOSER_SENTINEL_TOKEN or GITHUB_TOKEN); cannot push updated base"
    )
    sys.exit(68)

# Push updated base branch
run(
    [
        "git",
        "remote",
        "set-url",
        "origin",
        f"https://x-access-token:{token_value}@github.com/{repo}.git",
    ],
    check=True,
)
run(["git", "push", "origin", pr_base], check=True)

notice(f"Fast-forwarded '{pr_base}' from '{production_branch}' and pushed to origin")
print(json.dumps({"status": "updated", "base": pr_base, "from": production_branch}))
PY

