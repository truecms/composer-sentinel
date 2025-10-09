# Tasks: Sentinel AI Patch Recovery

**Input**: Design documents from `/specs/003-i-need-to/`
**Prerequisites**: plan.md (required), research.md, data-model.md, contracts/, quickstart.md

## Phase 3.1: Setup
- [X] T001 Update `Dockerfile` to install pinned `openai` and `httpx` versions via `pip install --no-cache-dir` alongside existing Python dependencies, documenting the additions in a comment for reproducibility.
- [X] T002 Create `fixtures/patch-failure/` with a minimal Composer project and outdated Drupal patch definition plus README notes so integration tests can mount a deterministic failure case.

## Phase 3.2: Tests First (TDD)
**CRITICAL: These tests MUST be written and MUST FAIL before ANY implementation**
- [X] T003 [P] Add contract test `tests/contract/test_ai_investigation_log_schema.py` that validates representative JSONL entries against `specs/003-i-need-to/contracts/ai-investigation-log.schema.json` using `jsonschema`.
- [X] T004 [P] Add contract test `tests/contract/test_action_summary_template.py` asserting rendered Markdown from a stub summary writer matches `specs/003-i-need-to/contracts/action-summary-template.md` structure.
- [X] T005 [P] Add integration test `tests/integration/test_ai_patch_recovery_success.py` simulating a patched retry succeeding with the fixture, expecting summary + log entries and workflow success state.
- [X] T006 [P] Add integration test `tests/integration/test_ai_patch_recovery_manual_needed.py` covering exhausted retries or unsafe patch adjustments, asserting manual-follow-up guidance in summary and preserved failure logging.
- [X] T007 [P] Add integration test `tests/integration/test_ai_patch_recovery_no_key.py` verifying workflow skips AI when `OPENAI_API_KEY` is absent and emits explanatory messaging.
- [X] T008 [P] Add unit tests `tests/unit/test_ai_patch_models.py` covering dataclass serialisation/deserialisation for all investigation entities.
- [X] T009 [P] Add unit tests `tests/unit/test_ai_patch_prompt.py` validating prompt sections, allowed/prohibited directives, and evidence expectations.
- [X] T010 [P] Add unit tests `tests/unit/test_ai_patch_composer.py` ensuring guardrails block major version changes and that composer commands are built correctly.
- [X] T011 [P] Add unit tests `tests/unit/test_ai_patch_logging.py` for JSONL log writer/reader, rate-limit events, and file append behaviour.

## Phase 3.3: Models & Core Modules
- [X] T012 Establish package skeleton `src/ai_patch_recovery/` with `__init__.py` and `models/__init__.py` exporting placeholder types.
- [X] T013 [P] Implement `AI Patch Investigation Session` dataclass in `src/ai_patch_recovery/models/session.py` with state transition helpers.
- [X] T014 [P] Implement `InvestigationStep` dataclass in `src/ai_patch_recovery/models/step.py` capturing action enums, sources, and file change descriptors.
- [X] T015 [P] Implement `PatchAdjustmentCandidate` dataclass in `src/ai_patch_recovery/models/candidate.py` encoding replacement URLs, guardrail flag, and composer command list.
- [X] T016 [P] Implement `ActionSummarySnapshot` dataclass in `src/ai_patch_recovery/models/summary.py` with convenience methods for Markdown rendering data.
- [X] T017 Implement JSONL logging utilities in `src/ai_patch_recovery/logging.py` to append, read, and summarise investigation steps, including log path discovery in `$RUNNER_TEMP`.
- [X] T018 Implement prompt builder in `src/ai_patch_recovery/prompt.py` assembling context, allowed/prohibited actions, evidence requirements, and output schema per research decisions.
- [X] T019 Implement OpenAI client wrapper with exponential backoff retry in `src/ai_patch_recovery/client.py`, supporting dry-run mode for tests.
- [X] T020 Implement Composer patch executor in `src/ai_patch_recovery/composer.py` to run guarded patch removals/updates and re-run the original composer command.
- [X] T021 Implement action summary renderer in `src/ai_patch_recovery/summary.py` that maps session data to the contract template sections.
- [X] T022 Implement orchestrator entrypoint in `src/ai_patch_recovery.py` combining logging, prompt generation, OpenAI call, composer executor, retry loop, and status reporting hooks.

## Phase 3.4: Integration & Workflow Wiring
- [X] T023 Update `src/sentinel.sh` to detect patch failures, pass context to `ai_patch_recovery.py`, honour exit codes, and maintain durable security PR flow on success/failure.
- [X] T024 Update `entrypoint.sh` to surface log path environment variables and invoke Python helper binaries within the container PATH.
- [X] T025 Update `src/render_pr.py` to append AI investigation findings to the durable PR summary section without overwriting previous runs.
- [X] T026 Update `templates/pr_body.md.tmpl` to include an "AI Investigation" block referencing summary links and evidence.

## Phase 3.5: Documentation, Telemetry & Release Prep
- [X] T027 [P] Update `README.md` with setup instructions for providing `OPENAI_API_KEY`, log inspection commands, and failure fallback behaviour.
- [X] T028 [P] Update `docs/composer-sentinel-spec-v3.md` with the AI patch recovery flow, logging guarantees, and configuration expectations.
- [X] T029 Add `CHANGELOG.md` entry `[1.0.3] - 2025-10-07` describing the AI-assisted patch recovery feature.
- [X] T030 Record execution of the regression suite commands (`pytest .tests/unit`, `pytest .tests/integration`, `bats .tests/contract`, `bash .tests/perf/test_large_lockfile.sh`) in `specs/003-i-need-to/plan.md` Progress Tracking once all implementation tasks pass.

## Phase 3.6: ARM Runner Enablement
- [X] T031 Document an ARM64 compatibility audit covering Docker base images, Python dependencies, and shell tooling in `specs/003-i-need-to/research.md`, flagging packages that require source builds or feature gates.
- [X] T032 Update the root `Dockerfile` to support deterministic multi-architecture builds (explicit `--platform` handling, architecture-neutral package installs) and annotate the changes for maintainers.
- [X] T033 Extend `.github/workflows/docker-build.yml` to build and publish a multi-arch manifest (`linux/amd64` + `linux/arm64`) via `docker/setup-buildx-action`, adding cache keys and tag parity safeguards.
- [X] T034 Expand `.github/workflows/tests.yml` to execute unit and integration suites on an `ubuntu-24.04-arm64` runner alongside the existing AMD64 job, capturing duration metrics in workflow outputs or artifacts.
- [X] T035 Update `examples/workflows/composer-sentinel.yml`, `examples/workflows/composer-sentinel-sync.yml`, and `examples/workflows/composer-sentinel-automerge.yml` with matrix-ready `runs-on` guidance so target projects can opt into ARM coverage.
- [X] T036 Refresh `docs/composer-sentinel-spec-v3.md` and `README.md` with instructions for enabling the ARM runner, troubleshooting notes, and rollout sequencing for downstream teams.
- [X] T037 Add `specs/003-i-need-to/quickstart.md` guidance describing how consuming repositories should stage the ARM rollout (matrix toggle, cache differences, validation checks) and link to monitoring expectations.
- [X] T038 After enabling ARM support, record dual-architecture smoke test results (Sentinel retry, AI dry-run, composer reinstall) in `specs/003-i-need-to/plan.md` Progress Tracking with explicit runner identifiers.
- [X] T039 Update `.codex/prompts/sentinel_embed.md` so Codex guidance explicitly prefers ARM-based GitHub Actions runners when generating or adjusting workflow recommendations.

## Dependencies
- T001 → T003-T030 (environment must include OpenAI dependencies before test execution).
- T002 → T005-T007 (integration tests rely on the deterministic patch failure fixture).
- T003-T011 must be completed (and failing) before starting T012-T030.
- T012 must complete before T013-T022 so the package structure exists.
- T013-T016 (dataclasses) must complete before T017-T022.
- T017-T021 must complete before T022 (orchestrator) and T023-T026 (workflow wiring).
- T022 must complete before T023-T026 to ensure callable entrypoint.
- T023 must complete before T025 because PR rendering depends on orchestrator output.
- Documentation and release tasks (T027-T030) occur after implementation (T017-T026) succeeds.
- ARM enablement tasks (T031-T039) follow the core feature rollout; complete T031 before beginning Docker and workflow changes (T032-T035), then update documentation and tracking items (T036-T039).

## Parallel Example
```
# After setup, run these independent test-writing tasks in parallel:
Task T003
Task T004
Task T005
Task T006
Task T007
Task T008 
Task T009
Task T010
Task T011
```

## Validation Checklist
- [X] Security-only scope enforced (AI only manipulates failing patches within guardrails).
- [X] Durable security PR branch sync and workflow wiring covered (T023).
- [X] Policy/template updates scheduled (T025-T026).
- [X] Observability/logging tasks covered (T017, T021, T023).
- [X] Tests precede implementation tasks (T003-T011 before T012+).
- [X] Regression suite run recorded before merge (T030).
- [X] Change log entry scheduled (T029).
- [X] `[P]` tasks only touch independent files.
- [X] Each task lists explicit file paths for execution.
- [X] ARM runner enablement scoped with downstream rollout and validation tasks captured (T031-T039).
