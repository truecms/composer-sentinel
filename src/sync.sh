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

# Enforce supported output format and mark variable as used
if [[ "${OUTPUT_FORMAT}" != "json" ]]; then
  echo "::error::Only --output json is supported (got '${OUTPUT_FORMAT}')" >&2
  exit 64
fi

python3 - "${REQUEST}" <<'PY'
import base64
import json
import os
import subprocess
import sys
import urllib.parse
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
merge_strategy = str(payload.get("merge_strategy") or "merge").strip().lower()
if merge_strategy not in {"merge", "ff-only"}:
    merge_strategy = "merge"

def allowed_token_secret_names() -> set[str]:
    allowed = {"GITHUB_TOKEN", "COMPOSER_SENTINEL_TOKEN"}
    raw = os.environ.get("SENTINEL_ALLOWED_TOKEN_SECRETS", "")
    for item in raw.split(","):
        candidate = item.strip()
        if candidate:
            allowed.add(candidate)
    return allowed


git_actor: Dict[str, Any] = payload.get("git_actor") or {}
token_secret = str(git_actor.get("token_secret") or "COMPOSER_SENTINEL_TOKEN").strip()
if token_secret not in allowed_token_secret_names():
    token_secret = "COMPOSER_SENTINEL_TOKEN"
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
    escaped = (
        str(msg)
        .replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )
    print(f"::notice::{escaped}", file=sys.stderr, flush=True)

def warning(msg: str) -> None:
    escaped = (
        str(msg)
        .replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )
    print(f"::warning::{escaped}", file=sys.stderr, flush=True)

def error(msg: str) -> None:
    escaped = (
        str(msg)
        .replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )
    print(f"::error::{escaped}", file=sys.stderr, flush=True)


def git_push_with_token(refspec: str) -> None:
    server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    server_host = urllib.parse.urlparse(server_url).netloc or "github.com"
    encoded = base64.b64encode(f"x-access-token:{token_value}".encode("utf-8")).decode("ascii")
    header = f"AUTHORIZATION: basic {encoded}"
    run(
        [
            "git",
            "-c",
            f"http.https://{server_host}/.extraheader={header}",
            "push",
            "origin",
            refspec,
        ],
        check=True,
    )

if pr_base == production_branch:
    notice("pr.base equals production.branch; nothing to sync")
    print(json.dumps({"status": "skipped", "reason": "same-branch", "base": pr_base, "from": production_branch}))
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

"""
Strategy selection
 - ff-only: fast-forward only. If not possible, skip.
 - merge:   fast-forward when possible, else create a merge commit.
"""

# Fetch both branches now that we know the base exists
run(["git", "fetch", "--prune", "origin", pr_base, production_branch], check=True)

# Determine if fast-forward is possible (origin/pr_base is ancestor of origin/production)
can_ff = (
    subprocess.run(
        [
            "git",
            "merge-base",
            "--is-ancestor",
            f"origin/{pr_base}",
            f"origin/{production_branch}",
        ],
        cwd=str(workspace),
    ).returncode
    == 0
)

# Prepare local branch
run(["git", "checkout", "-B", pr_base, f"origin/{pr_base}"], check=True)

before = run(["git", "rev-parse", "HEAD"], capture_output=True)
before_sha = (before.stdout or "").strip()

status = "skipped"
reason: Optional[str] = None

if merge_strategy == "ff-only":
    if not can_ff:
        warning(
            f"Fast-forward not possible for '{pr_base}' from '{production_branch}'; skipping per ff-only strategy"
        )
        print(
            json.dumps(
                {
                    "status": "skipped",
                    "reason": "ff-not-possible",
                    "base": pr_base,
                    "from": production_branch,
                }
            )
        )
        sys.exit(0)
    merge = run(["git", "merge", "--ff-only", f"origin/{production_branch}"])
    if merge.returncode != 0:
        warning("Fast-forward merge failed unexpectedly; skipping push.")
        print(
            json.dumps(
                {
                    "status": "skipped",
                    "reason": "ff-merge-failed",
                    "base": pr_base,
                    "from": production_branch,
                }
            )
        )
        sys.exit(0)
    status = "fast-forward"
else:  # merge strategy
    if can_ff:
        merge = run(["git", "merge", "--ff-only", f"origin/{production_branch}"])
        if merge.returncode != 0:
            warning("Fast-forward failed unexpectedly; falling back to merge commit")
            merge = run(["git", "merge", "--no-edit", f"origin/{production_branch}"])
            if merge.returncode != 0:
                warning("Merge commit failed; aborting and skipping push.")
                run(["git", "merge", "--abort"], check=False)
                print(
                    json.dumps(
                        {
                            "status": "skipped",
                            "reason": "merge-failed",
                            "base": pr_base,
                            "from": production_branch,
                        }
                    )
                )
                sys.exit(0)
        status = "fast-forward"
    else:
        merge = run(["git", "merge", "--no-edit", f"origin/{production_branch}"])
        if merge.returncode != 0:
            warning(
                "Merge conflicts encountered; aborting merge and skipping push. Manual resolution required."
            )
            run(["git", "merge", "--abort"], check=False)
            print(
                json.dumps(
                    {
                        "status": "skipped",
                        "reason": "conflict",
                        "base": pr_base,
                        "from": production_branch,
                    }
                )
            )
            sys.exit(0)
        status = "merged"

# If nothing changed, skip push
after = run(["git", "rev-parse", "HEAD"], capture_output=True)
after_sha = (after.stdout or "").strip()
if after_sha == before_sha:
    notice("No changes after sync; skipping push")
    print(json.dumps({"status": "skipped", "reason": "up-to-date", "base": pr_base, "from": production_branch}))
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

# Push updated base branch without embedding token in remote URL
git_push_with_token(pr_base)

if status == "fast-forward":
    notice(f"Fast-forwarded '{pr_base}' from '{production_branch}' and pushed to origin")
else:
    notice(
        f"Merged '{production_branch}' into '{pr_base}' (merge strategy) and pushed to origin"
    )
print(json.dumps({"status": status, "base": pr_base, "from": production_branch}))
PY
