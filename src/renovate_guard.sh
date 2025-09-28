#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE' >&2
Usage: renovate_guard.sh check --mode <off|warn|block> [--signals <path>]

Commands:
  check    Evaluate Renovate activity and emit JSON payload describing the guard result.

Options:
  --mode       Guard mode (off, warn, block)
  --signals    Path to JSON file describing Renovate signals (optional).
USAGE
}

if [[ $# -lt 1 ]]; then
  usage
  exit 64
fi

command="$1"
shift

case "$command" in
  check)
    MODE="off"
    SIGNALS=""

    while [[ $# -gt 0 ]]; do
      case "$1" in
        --mode)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --mode" >&2; exit 64; }
          MODE="$2"
          shift 2
          ;;
        --signals)
          [[ $# -ge 2 ]] || { echo "::error::Missing value for --signals" >&2; exit 64; }
          SIGNALS="$2"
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

    case "$MODE" in
      off|warn|block) ;;
      *)
        echo "::error::Invalid --mode '$MODE'. Expected off|warn|block." >&2
        exit 65
        ;;
    esac

    python3 - "$MODE" "$SIGNALS" <<'PY'
import json
import sys
from pathlib import Path

mode = sys.argv[1]
signals_path = sys.argv[2]

signals = {"open_prs": []}
if signals_path:
    path = Path(signals_path)
    if not path.exists():
        print(f"::error::Signals file not found: {signals_path}", file=sys.stderr)
        sys.exit(66)
    signals = json.loads(path.read_text())

open_prs = signals.get("open_prs", []) or []

if mode == "off" or not open_prs:
    payload = {
        "status": "ok",
        "message": "No Renovate activity detected or guard disabled.",
        "open_pr_count": len(open_prs),
    }
else:
    result = "warn" if mode == "warn" else "block"
    descriptor = "warned" if result == "warn" else "blocked"
    payload = {
        "status": result,
        "message": f"Renovate guard {descriptor} due to {len(open_prs)} Renovate pull request(s).",
        "open_pr_count": len(open_prs),
        "pull_requests": open_prs,
    }

print(json.dumps(payload))
PY
    ;;
  --help|-h)
    usage
    ;;
  *)
    echo "::error::Unknown command '$command'" >&2
    usage
    exit 64
    ;;
esac
