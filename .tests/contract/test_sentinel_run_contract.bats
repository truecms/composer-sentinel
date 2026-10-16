#!/usr/bin/env bats

setup_file() {
  export SENTINEL_FIXTURE="${BATS_TEST_DIRNAME}/fixtures/sentinel-request.json"
  export SENTINEL_SKIP_RUNTIME_INSTALL=1
  export REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
  cd "${REPO_ROOT}"
}

@test "sentinel emits contract-compliant JSON response" {
  run ./entrypoint.sh sentinel --request "${SENTINEL_FIXTURE}" --output json

  [ "$status" -eq 0 ]
  payload="$(printf '%s\n' "$output" | tail -n 1)"

  jq -e '.pr | has("number")' <<<"$payload" >/dev/null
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

@test "sentinel requires sync workflow when production branch diverges" {
  tmp_request="${BATS_TEST_TMPDIR}/requires-sync.json"
  workspace_dir="${BATS_TEST_TMPDIR}/workspace"
  mkdir -p "${workspace_dir}"
  policy_file="${BATS_TEST_TMPDIR}/policy.yml"
  cat >"${policy_file}" <<'YAML'
pr:
  base: renovate
production:
  branch: main
  workflow_sync: true
runtime:
  php:
    version: "8.2"
YAML
  cat >"${tmp_request}" <<JSON
{
  "repo": "truecms/example",
  "run_id": "321",
  "policy_path": "${policy_file}",
  "production_branch": "main",
  "production_workflow_sync": true,
  "pr_base": "renovate",
  "durable_pr": {
    "branch": "deps/composer-sentinel",
    "base": "renovate"
  },
  "allow_self_update": false,
  "renovate_guard_mode": "warn"
}
JSON

  run env \
    GITHUB_WORKSPACE="${workspace_dir}" \
    INPUT_POLICY_PATH="${policy_file}" \
    SENTINEL_SKIP_RUNTIME_INSTALL=1 \
    ./entrypoint.sh sentinel --request "${tmp_request}" --output json

  [ "$status" -eq 67 ]
  [[ "$output" == *"requires .github/workflows/composer-sentinel-sync.yml"* ]]
}
