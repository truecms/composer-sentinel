#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE' >&2
Usage: null_severity_issue.sh render --request <path>

Commands:
  render    Produce issue payload JSON for unknown severity advisories.

Required flags for render:
  --request Path to JSON payload describing the unknown severity aggregation.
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
    payload = json.loads(request_path.read_text())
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
        current=pkg.get("current") or pkg.get("current_version") or pkg.get("introduced") or "?",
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
  --help|-h)
    usage
    ;;
  *)
    echo "::error::Unknown command '${command}'" >&2
    usage
    exit 64
    ;;
esac
