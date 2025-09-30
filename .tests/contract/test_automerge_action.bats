#!/usr/bin/env bats

setup_file() {
  export AUTOMERGE_FIXTURE="${BATS_TEST_DIRNAME}/fixtures/automerge-request.json"
  export AUTOMERGE_TEST_MODE="1"
  export COMPOSER_SENTINEL_TOKEN="test-token"
  export REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
  cd "${REPO_ROOT}"
}

@test "automerge merges durable PR when checks succeed" {
  run ./entrypoint.sh automerge --request "${AUTOMERGE_FIXTURE}" --output json

  [ "$status" -eq 0 ]
  payload="$(printf '%s\n' "$output" | tail -n 1)"
  jq -e '.result == "merged"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
  jq -e '.merge_sha | type == "string"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
}

@test "automerge provides skip reason when branch not ready" {
  run ./entrypoint.sh automerge --request "${AUTOMERGE_FIXTURE}" --output json --simulate pending

  [ "$status" -eq 0 ]
  payload="$output"
  jq -e '.result == "skipped"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
  jq -e '.reason | type == "string"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
}

@test "automerge blocks when policy forbids auto merge" {
  run ./entrypoint.sh automerge --request "${AUTOMERGE_FIXTURE}" --output json --simulate blocked

  [ "$status" -eq 0 ]
  payload="$output"
  jq -e '.result == "blocked"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
  jq -e '.reason | type == "string"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
}

@test "automerge request honours pr.base over production branch" {
  policy_file="${BATS_TEST_TMPDIR}/policy.yml"
  cat >"${policy_file}" <<'YAML'
runtime:
  php:
    version: "8.2"
pr:
  base: renovate
production:
  branch: main
merge_policy:
  allow_auto_merge: true
YAML
  run env \
    GITHUB_WORKSPACE="${REPO_ROOT}" \
    INPUT_POLICY_PATH="${policy_file}" \
    AUTOMERGE_TEST_MODE="1" \
    COMPOSER_SENTINEL_TOKEN="dummy-token" \
    ./entrypoint.sh automerge --output json

  [ "$status" -eq 0 ]
  request_file="/tmp/automerge-request.json"
  jq -e '.pr_base == "renovate"' "${request_file}" >/dev/null
  [ "$?" -eq 0 ]
  jq -e '.production_branch == "main"' "${request_file}" >/dev/null
  [ "$?" -eq 0 ]
}
