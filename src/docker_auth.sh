#!/usr/bin/env bash
set -euo pipefail

log() {
  local level="$1"
  local message="$2"
  printf '::%s::%s\n' "$level" "$message" >&2
}

perform_login() {
  local prefix="$1"
  local registry_var="${prefix}_REGISTRY"
  local username_var="${prefix}_USERNAME"
  local password_var="${prefix}_PASSWORD"
  local token_var="${prefix}_TOKEN"

  local registry="${!registry_var-}"
  if [[ -z "${registry}" ]]; then
    return 0
  fi

  if ! command -v docker >/dev/null 2>&1; then
    log warning "Docker CLI not available; skipping registry login for ${registry}"
    return 0
  fi

  local username="${!username_var-}"
  local secret="${!password_var-}"
  if [[ -z "${secret}" ]]; then
    secret="${!token_var-}"
  fi

  if [[ -z "${username}" || -z "${secret}" ]]; then
    log warning "Missing credentials for Docker registry ${registry}; skipping login"
    return 0
  fi

  if ! printf '%s' "${secret}" | docker login "${registry}" --username "${username}" --password-stdin >/dev/null 2>&1; then
    log warning "Docker login to ${registry} failed; check credentials"
    return 0
  fi

  log notice "Authenticated to Docker registry ${registry}"
  return 0
}

case "${1-}" in
  login)
    perform_login "SENTINEL_DOCKER"
    perform_login "SENTINEL_TARGET_DOCKER"
    ;;
  *)
    log error "Unsupported docker_auth command '${1-}'."
    exit 64
    ;;
 esac
