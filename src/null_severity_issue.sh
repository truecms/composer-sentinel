#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"

usage() {
  cat <<'USAGE' >&2
Usage: null_severity_issue.sh <command> [options]

Commands:
  render    Produce issue payload JSON for unknown severity advisories.
  sync      Create or update the consolidated issue on GitHub using the render payload.

Render options:
  --request Path to JSON payload describing the unknown severity aggregation.

Sync options:
  --request     Path to JSON payload describing the unknown severity aggregation.
  --repo        Repository in owner/name format (required).
  --issue-number Existing GitHub issue number to update (optional).
  --token       GitHub token (defaults to $GITHUB_TOKEN).
  --api-url     GitHub API base URL (defaults to $GITHUB_API_URL or https://api.github.com).
  --dry-run     Print actions without making API calls.
USAGE
}

command=""
REQUEST=""

if [[ $# -lt 1 ]]; then
  usage
  exit 64
fi

command="$1"
shift

case "$command" in
  render)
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
import sys
from datetime import datetime
from pathlib import Path

if len(sys.argv) < 2:
    print("::error::Missing request path", file=sys.stderr)
    sys.exit(64)

request_path = Path(sys.argv[1])
try:
    payload = json.loads(request_path.read_text(encoding="utf-8"))
except json.JSONDecodeError as exc:  # pragma: no cover
    print(f"::error::Failed to parse request JSON: {exc}", file=sys.stderr)
    sys.exit(65)

run_id = payload.get("run_id", "unknown-run")
timestamp = payload.get("timestamp") or datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
packages = payload.get("packages", [])
policy = payload.get("policy", {})
unknown_policy = policy.get("unknown_severity", {})
durable_pr = payload.get("durable_pr", {})

labels = set(unknown_policy.get("labels", []))
labels.update({"security", "priority: high", "composer-sentinel:unknown-severity"})
labels_list = sorted(labels)

assignees = unknown_policy.get("assignees", [])

first_package = packages[0]["package"] if packages else "multiple packages"
title = f"composer-sentinel: advisories with unknown severity - {first_package}"

package_list = ", ".join(pkg.get("package", "") for pkg in packages) or "None"
action_link = payload.get("action_url") or "(not provided)"
pr_link = durable_pr.get("url") or "(not provided)"
owner = unknown_policy.get("owner") or "@todo"

header_lines = [
    f"## Sentinel Run {run_id} ({timestamp})",
    f"- Packages: {package_list}",
    f"- Action: {action_link}",
    f"- Durable PR: {pr_link}",
    f"- Required Owner: {owner}",
    "",
]

def render_row(pkg):
    return "| {package} | {advisory} | {current} | {recommended} | {notes} |".format(
        package=pkg.get("package", ""),
        advisory=pkg.get("advisory_id", ""),
        current=pkg.get("current")
        or pkg.get("current_version")
        or pkg.get("introduced")
        or "?",
        recommended=pkg.get("recommended")
        or pkg.get("recommended_fix")
        or "manual",
        notes=pkg.get("notes", "Needs review"),
    )

rows = [
    "| Package | Advisory | Current | Recommended | Notes |",
    "|---------|----------|---------|-------------|-------|",
]
rows.extend(render_row(pkg) for pkg in packages)

body = "\n".join(header_lines + rows)

items = [
    {
        "package": pkg.get("package", ""),
        "advisory_id": pkg.get("advisory_id", ""),
        "current": pkg.get("current")
        or pkg.get("current_version")
        or pkg.get("introduced"),
        "recommended": pkg.get("recommended")
        or pkg.get("recommended_fix")
        or "manual",
        "notes": pkg.get("notes", "Needs review"),
    }
    for pkg in packages
]

response = {
    "title": title,
    "labels": labels_list,
    "assignees": assignees,
    "body": body,
    "items": items,
    "run_id": run_id,
}

print(json.dumps(response))
PY
    ;;
  sync)
    REPO=""
    ISSUE_NUMBER=""
    TOKEN="${GITHUB_TOKEN:-}"
    API_URL="${GITHUB_API_URL:-https://api.github.com}"
    DRY_RUN="false"

    while [[ $# -gt 0 ]]; do
      case "$1" in
        --request)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --request" >&2; usage; exit 64; }
          REQUEST="$2"
          shift 2
          ;;
        --repo)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --repo" >&2; usage; exit 64; }
          REPO="$2"
          shift 2
          ;;
        --issue-number)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --issue-number" >&2; usage; exit 64; }
          ISSUE_NUMBER="$2"
          shift 2
          ;;
        --token)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --token" >&2; usage; exit 64; }
          TOKEN="$2"
          shift 2
          ;;
        --api-url)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --api-url" >&2; usage; exit 64; }
          API_URL="$2"
          shift 2
          ;;
        --dry-run)
          DRY_RUN="true"
          shift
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

    if [[ -z "${REPO}" ]]; then
      echo "::error::--repo is required for sync" >&2
      usage
      exit 64
    fi

    if [[ -z "${TOKEN}" ]]; then
      echo "::error::GITHUB_TOKEN or --token is required for sync" >&2
      exit 65
    fi

    tmp_payload="$(mktemp)"
    trap 'rm -f "$tmp_payload"' EXIT

    "$0" render --request "${REQUEST}" >"${tmp_payload}"

    _SENTINEL_SYNC_TOKEN="${TOKEN}" python3 - "${REQUEST}" "${tmp_payload}" "${REPO}" "${ISSUE_NUMBER}" "${API_URL}" "${DRY_RUN}" "${SCRIPT_DIR}" <<'PY'
import json
import os
import sys
from pathlib import Path

request_path = Path(sys.argv[1])
render_path = Path(sys.argv[2])
repo = sys.argv[3]
issue_number = sys.argv[4]
token = os.environ.get("_SENTINEL_SYNC_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
api_url = sys.argv[5] or os.environ.get("GITHUB_API_URL", "https://api.github.com")
dry_run = sys.argv[6].lower() == "true"
src_dir = Path(sys.argv[7])

if not token:
    print("::error::GITHUB_TOKEN or --token is required for sync", file=sys.stderr)
    sys.exit(65)

sys.path.insert(0, str(src_dir))
from render_pr import GitHubClient, GitHubError  # pylint: disable=import-error

try:
    rendered = json.loads(render_path.read_text(encoding="utf-8"))
except json.JSONDecodeError as exc:  # pragma: no cover - defensive
    print(f"::error::Failed to parse rendered payload: {exc}", file=sys.stderr)
    sys.exit(65)

try:
    client = GitHubClient(token=token, api_url=api_url)
except ValueError as exc:
    print(f"::error::Invalid GitHub client configuration: {exc}", file=sys.stderr)
    sys.exit(65)
issue = None
if issue_number:
    try:
        issue = client.get_issue(repo, int(issue_number))
    except GitHubError as exc:
        if exc.status != 404:
            print(f"::error::Failed to load issue {issue_number}: {exc}", file=sys.stderr)
            sys.exit(1)
        issue = None

if issue is None:
    label_query = "composer-sentinel:unknown-severity"
    for candidate in client.iter_issues(repo, state="open", labels=label_query):
        title = candidate.get("title", "")
        if title.startswith("composer-sentinel: advisories with unknown severity"):
            issue = candidate
            break

payload = {
    "title": rendered.get("title", "composer-sentinel: advisories with unknown severity"),
    "body": rendered.get("body", ""),
    "labels": rendered.get("labels", []),
    "state": "open",
}

assignees = rendered.get("assignees") or []
if assignees:
    payload["assignees"] = assignees

action = "update" if issue else "create"

if dry_run:
    number = issue.get("number") if issue else None
    print(json.dumps({"action": action, "issue_number": number, "body_length": len(payload["body"]) }))
    sys.exit(0)

try:
    if issue:
        updated = client.update_issue(repo, issue.get("number"), payload)
        number = updated.get("number") or issue.get("number")
        print(json.dumps({"status": "updated", "issue_number": number}))
        print(f"::notice::Updated unknown severity issue #{number}")
    else:
        created = client.create_issue(repo, payload)
        number = created.get("number")
        print(json.dumps({"status": "created", "issue_number": number}))
        print(f"::notice::Created unknown severity issue #{number}")
except GitHubError as exc:
    print(f"::error::Failed to sync unknown severity issue: {exc}", file=sys.stderr)
    sys.exit(1)
PY
    ;;
  --help|-h)
    usage
    ;;
  *)
    echo "::error::Unknown command '${command}'" >&2
    usage
    exit 64
    ;;
esac
