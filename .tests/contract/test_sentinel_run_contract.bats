#!/usr/bin/env bats

setup_file() {
  export SENTINEL_FIXTURE="${BATS_TEST_DIRNAME}/fixtures/sentinel-request.json"
}

@test "sentinel emits contract-compliant JSON response" {
  run ./entrypoint.sh sentinel --request "${SENTINEL_FIXTURE}" --output json

  [ "$status" -eq 0 ]

  run jq -e '.pr.number' <<<"$output"
  [ "$status" -eq 0 ]

  run jq -e '.summary.resolved | type == "array"' <<<"$output"
  [ "$status" -eq 0 ]

  run jq -e '.warnings | type == "array"' <<<"$output"
  [ "$status" -eq 0 ]
}

@test "sentinel rejects non-security updates" {
  run ./entrypoint.sh sentinel --request "${SENTINEL_FIXTURE}" --output json --allow-non-security

  [ "$status" -ne 0 ]
  [[ "$output" == *"security-only"* ]]
}
