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

main() {
  if [[ $# -lt 1 ]]; then
    echo "::error::Missing command. Expected 'sentinel' or 'automerge'." >&2
    exit 64
  fi

  local command="$1"
  shift || true

  case "${command}" in
    sentinel)
      exec "$(resolve_script "sentinel")" "$@"
      ;;
    automerge)
      exec "$(resolve_script "automerge")" "$@"
      ;;
    *)
      echo "::error::Unknown command '${command}'. Supported commands: sentinel, automerge." >&2
      exit 64
      ;;
  esac
}

main "$@"
