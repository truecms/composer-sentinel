#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE' >&2
Usage: automerge --request <path> [--output json] [--simulate <pending|blocked>]

Required flags:
  --request   Path to JSON payload describing the durable PR state.

Optional flags:
  --output    Only "json" supported (default: json)
  --simulate  Force a specific outcome (pending|blocked).
USAGE
}

REQUEST=""
OUTPUT_FORMAT="json"
SIMULATE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --request)
      [[ $# -ge 2 ]] || { echo "::error::Missing value for --request" >&2; usage; exit 64; }
      REQUEST="$2"
      shift 2
      ;;
    --output)
      [[ $# -ge 2 ]] || { echo "::error::Missing value for --output" >&2; usage; exit 64; }
      OUTPUT_FORMAT="$2"
      shift 2
      ;;
    --simulate)
      [[ $# -ge 2 ]] || { echo "::error::Missing value for --simulate" >&2; usage; exit 64; }
      SIMULATE="$2"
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

if [[ "${OUTPUT_FORMAT}" != "json" ]]; then
  echo "::error::Unsupported output format '${OUTPUT_FORMAT}'. Only 'json' is supported." >&2
  exit 65
fi

case "$SIMULATE" in
  ""|pending|blocked) ;;
  *)
    echo "::error::Unsupported simulate mode '$SIMULATE'" >&2
    exit 65
    ;;
esac

python3 - "${REQUEST}" "${SIMULATE}" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

request_path = Path(sys.argv[1])
simulate = sys.argv[2]

try:
    payload = json.loads(request_path.read_text())
except json.JSONDecodeError as exc:  # pragma: no cover - defensive
    print(f"::error::Failed to parse request JSON: {exc}", file=sys.stderr)
    sys.exit(65)

repo = payload.get("repo", "unknown/repo")
run_id = str(payload.get("run_id", "0"))
pr_number = int(payload.get("pr_number", 0)) or 0
merge_method = payload.get("merge_method", "merge")
required_checks = payload.get("required_checks", [])
checks_ok = payload.get("checks_ok", True)
allow_merge = payload.get("allow_merge", True)
force_merge = payload.get("force_merge", False)

if simulate == "pending":
    result = {
        "result": "skipped",
        "reason": "Required checks still pending or failing.",
    }
    print(json.dumps(result))
    sys.exit(0)

if simulate == "blocked":
    result = {
        "result": "blocked",
        "reason": "Policy requires manual approval before merging.",
    }
    print(json.dumps(result))
    sys.exit(0)

if not allow_merge and not force_merge:
    result = {
        "result": "blocked",
        "reason": "Auto-merge disabled by policy.",
    }
    print(json.dumps(result))
    sys.exit(0)

if not checks_ok and required_checks:
    result = {
        "result": "skipped",
        "reason": "One or more required checks have not succeeded.",
    }
    print(json.dumps(result))
    sys.exit(0)

merge_sha = hashlib.sha1(f"{repo}:{run_id}:{pr_number}".encode()).hexdigest()

result = {
    "result": "merged",
    "merge_sha": merge_sha,
    "method": merge_method,
}

print(json.dumps(result))
PY
