#!/usr/bin/env bats

setup_file() {
  export SENTINEL_FIXTURE="${BATS_TEST_DIRNAME}/fixtures/sentinel-request.json"
  REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
  cd "${REPO_ROOT}"
}

@test "sentinel emits contract-compliant JSON response" {
  run ./entrypoint.sh sentinel --request "${SENTINEL_FIXTURE}" --output json

  [ "$status" -eq 0 ]
  payload="$output"

  jq -e '.pr.number' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]

  jq -e '.summary.resolved | type == "array"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]

  jq -e '.warnings | type == "array"' <<<"$payload" >/dev/null
  [ "$?" -eq 0 ]
}

@test "sentinel rejects non-security updates" {
  run ./entrypoint.sh sentinel --request "${SENTINEL_FIXTURE}" --output json --allow-non-security

  [ "$status" -ne 0 ]
  [[ "$output" == *"security-only"* ]]
}
