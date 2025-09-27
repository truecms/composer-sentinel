# Tasks: Composer Sentinel Security Automation

**Input**: Design documents from `/specs/002-check-docs-composer/`
**Prerequisites**: plan.md (required), research.md, data-model.md, contracts/, quickstart.md

## Execution Flow (main)
```
1. Load plan.md from feature directory
   → Extract tech stack, structure, constitutional gates
2. Load design artifacts (research, data-model, contracts, quickstart)
   → Map entities, endpoints, scenarios to tasks
3. Validate constitutional alignment (security-only, durable PR, policy traceability, always-green, observability)
4. Generate dependency-ordered tasks with TDD-first sequencing and [P] flags for parallel-safe work
5. Provide parallel execution example for the task agent
6. Output tasks.md for implementation phase (/tasks command result)
```

## Phase 3.1: Setup
- [ ] **T001** Establish test scaffolding: create `tests/contract/`, `tests/integration/`, `tests/unit/`, and `tests/fixtures/` directories plus a shared `pytest.ini` so Bats/Pytest harnesses can discover tests.
- [ ] **T002** Create `scripts/run-tests.sh` that executes Bats suites then Pytest, and update (or create) a root `Makefile` target `test` to call the script for consistent local/CI runs.

## Phase 3.2: Tests First (TDD)
**MUST write and watch these fail before touching implementation files**
- [ ] **T003 [P]** Add contract test `tests/contract/test_github_rest.bats` that mocks sentinel’s GitHub REST calls to verify endpoints defined in `contracts/github-rest.yaml` (create vs update durable PR, issue append).
- [ ] **T004 [P]** Add Pytest integration test `tests/integration/test_sentinel_pr_flow.py` that simulates a vulnerable audit run and asserts the durable PR branch reuse, append-only body update, and zero exit status.
- [ ] **T005 [P]** Add Pytest integration test `tests/integration/test_runtime_breach.py` that forces a >5 minute run (e.g., `SENTINEL_FAKE_DURATION`) and asserts the workflow stays green while a consolidated issue entry is posted.
- [ ] **T006 [P]** Add Pytest unit test `tests/unit/test_render_pr.py` covering runtime summary rendering (ensures new section text is appended, not overwritten).
- [ ] **T007 [P]** Add Bats unit test `tests/unit/test_null_severity_issue.sh` ensuring `src/null_severity_issue.sh` adds runtime breach JSON to the consolidated issue payload without clobbering unknown-severity advisories.

## Phase 3.3: Core Implementation (run only after T003–T007 fail)
- [ ] **T008** Update `src/sentinel.sh` to measure wall-clock runtime, honor `SENTINEL_FAKE_DURATION` for tests, and trigger actionable-failure handling that remains exit-zero while invoking the issue/PR update helpers.
- [ ] **T009** Extend `src/null_severity_issue.sh` to append structured runtime breach entries (timestamp, duration, affected packages) when invoked by sentinel, reusing the consolidated issue metadata from policy.
- [ ] **T010** Enhance `src/render_pr.py` to incorporate the runtime breach summary into the append-only PR body alongside advisory tables.
- [ ] **T011** Update `templates/pr_body.md.tmpl` to add a “Runtime Summary” section that lists breach events and links to the consolidated issue for auditability.

## Phase 3.4: Integration & Observability
- [ ] **T012** Introduce reusable fixtures under `tests/fixtures/` (e.g., `runtime_breach_issue.json`, `pr_body_runtime.md`) and wire sentinel/null_severity tests to load them so logging/issue bodies remain auditable and deterministic.
- [ ] **T013** Ensure `scripts/run-tests.sh` is invoked in CI by adding/adjusting the relevant GitHub Actions workflow (create `.github/workflows/tests.yml` or update existing workflow) so the new Bats/Pytest suites gate future changes.

## Phase 3.5: Polish
- [ ] **T014 [P]** Refresh repository documentation outside `docs/composer-sentinel-spec-v3.md` (e.g., `README.md` or `AGENTS.md` changelog section) to note runtime breach behavior, quickstart steps, and how to inspect consolidated issues.

## Dependencies
- T001 → T002 (test harness before runner wiring).
- T002 → T003–T007 (tests require runnable harness).
- T003–T007 → T008–T011 (implementation waits for failing tests).
- T008 → T009 (issue script relies on sentinel runtime fields).
- T009 → T010 (PR render depends on issue payload structure).
- T010 → T011 (template update reflects new render output).
- T008–T011 → T012 (fixtures validated after core logic exists).
- T012 → T013 (CI workflow references new fixtures/tests).
- T008–T013 → T014 (documentation updated last).

## Parallel Execution Example
```
# After completing T002, run these in parallel:
Task agent run T003
Task agent run T004
Task agent run T005
Task agent run T006
Task agent run T007
```

## Validation Checklist
- [ ] Security-only scope enforced (no non-security Composer updates introduced).
- [ ] Durable security PR branch maintenance covered (T004, T008).
- [ ] Policy/schema/templating traceability covered (T009–T011).
- [ ] Observability + runtime breach logging accounted for (T005, T008–T012).
- [ ] All tests precede implementation tasks.
- [ ] [P] flags only on independent files.
- [ ] Each task names concrete file paths.
- [ ] Documentation task avoids modifying `docs/composer-sentinel-spec-v3.md` per governance rule.
