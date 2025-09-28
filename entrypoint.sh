#!/usr/bin/env bash
set -euo pipefail

main() {
  if [[ $# -lt 1 ]]; then
    echo "::error::Missing command. Expected 'sentinel' or 'automerge'." >&2
    exit 64
  fi

  local command="$1"
  shift || true

  case "$command" in
    sentinel)
      exec /workspace/src/sentinel.sh "$@"
      ;;
    automerge)
      exec /workspace/src/automerge.sh "$@"
      ;;
    *)
      echo "::error::Unknown command '$command'. Supported commands: sentinel, automerge." >&2
      exit 64
      ;;
  esac
}

main "$@"
