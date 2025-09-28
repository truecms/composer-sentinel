#!/usr/bin/env bats

setup_file() {
  export AUTOMERGE_FIXTURE="${BATS_TEST_DIRNAME}/fixtures/automerge-request.json"
}

@test "automerge merges durable PR when checks succeed" {
  run ./entrypoint.sh automerge --request "${AUTOMERGE_FIXTURE}" --output json

  [ "$status" -eq 0 ]

  run jq -e '.result == "merged"' <<<"$output"
  [ "$status" -eq 0 ]
  run jq -e '.merge_sha | type == "string"' <<<"$output"
  [ "$status" -eq 0 ]
}

@test "automerge provides skip reason when branch not ready" {
  run ./entrypoint.sh automerge --request "${AUTOMERGE_FIXTURE}" --output json --simulate pending

  [ "$status" -eq 0 ]
  run jq -e '.result == "skipped"' <<<"$output"
  [ "$status" -eq 0 ]
  run jq -e '.reason | type == "string"' <<<"$output"
  [ "$status" -eq 0 ]
}

@test "automerge blocks when policy forbids auto merge" {
  run ./entrypoint.sh automerge --request "${AUTOMERGE_FIXTURE}" --output json --simulate blocked

  [ "$status" -eq 0 ]
  run jq -e '.result == "blocked"' <<<"$output"
  [ "$status" -eq 0 ]
  run jq -e '.reason | type == "string"' <<<"$output"
  [ "$status" -eq 0 ]
}
