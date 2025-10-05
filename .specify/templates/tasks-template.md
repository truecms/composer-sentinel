# Tasks: [FEATURE NAME]

**Input**: Design documents from `/specs/[###-feature-name]/`
**Prerequisites**: plan.md (required), research.md, data-model.md, contracts/

## Execution Flow (main)
```
1. Load plan.md from feature directory
   → If not found: ERROR "No implementation plan found"
   → Extract: tech stack, libraries, structure
2. Load optional design documents:
   → data-model.md: Extract entities → model tasks
   → contracts/: Each file → contract test task
   → research.md: Extract decisions → setup tasks
3. Validate constitutional alignment
   → Scope security-only Composer advisories? If not: ERROR "Constitution breach: security-only"
   → Durable security PR branch defined? If not: ERROR "Define Sentinel PR flow"
   → Observability + policy updates captured? If not: WARN "Add traceability tasks"
4. Generate tasks by category:
   → Security PR Maintenance: branch sync, composer audit runs, durable PR updates
   → Policy & Schema: `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml` when migrating), JSON schema, templates
   → Tests: contract, integration, regression (must fail first)
   → Core Automation: sentinel/auto-merge logic, GitHub API integrations
   → Observability & Reporting: logging, annotations, issue automation
   → Polish: documentation, performance, runbooks
5. Apply task rules:
   → Different files = mark [P] for parallel
   → Same file = sequential (no [P])
   → Tests before implementation (TDD)
6. Number tasks sequentially (T001, T002...)
7. Generate dependency graph
8. Create parallel execution examples
9. Validate task completeness:
   → Security-only updates enforced?
   → Durable PR and branch sync covered?
   → Policy/schema updates scheduled?
   → Observability/reporting tasks included?
   → All tests precede implementation?
10. Return: SUCCESS (tasks ready for execution)
```

## Format: `[ID] [P?] Description`
- **[P]**: Can run in parallel (different files, no dependencies)
- Include exact file paths in descriptions

## Path Conventions
- **Single project**: `src/`, `tests/` at repository root
- **Web app**: `backend/src/`, `frontend/src/`
- **Mobile**: `api/src/`, `ios/src/` or `android/src/`
- Paths shown below assume single project - adjust based on plan.md structure

## Phase 3.1: Setup
- [ ] T001 Validate Docker entrypoint wiring in actions/sentinel/action.yml and entrypoint.sh for the `sentinel` command.
- [ ] T002 Pin Composer ≥ 2.8.0 in Dockerfile and document the check in docs/composer-sentinel-spec-v3.md.
- [ ] T003 [P] Sync or create the durable security PR branch in src/sentinel.sh using the configured production branch.

## Phase 3.2: Tests First (TDD) ⚠️ MUST COMPLETE BEFORE 3.3
**CRITICAL: These tests MUST be written and MUST FAIL before ANY implementation**
- [ ] T004 [P] Contract test composer audit parsing in tests/contract/test_composer_audit.sh.
- [ ] T005 [P] Integration test durable PR body update in tests/integration/test_pr_body_update.py.
- [ ] T006 [P] Integration test unknown severity issue lifecycle in tests/integration/test_unknown_severity.py.
- [ ] T007 [P] Unit test policy validation CLI in tests/unit/test_policy_validation.py.

## Phase 3.3: Core Implementation (ONLY after tests are failing)
- [ ] T008 [P] Implement composer audit handling and rollback safeguards in src/sentinel.sh.
- [ ] T009 [P] Render run summaries and advisory tables in src/render_pr.py.
- [ ] T010 [P] Enforce policy schema updates in src/validate_policy.py and schemas/policy.schema.json.
- [ ] T011 [P] Respect durable PR gating in src/automerge.sh.
- [ ] T012 Manage unknown severity escalation in src/null_severity_issue.sh.
- [ ] T013 Harden branch sync and rebase logic in src/sentinel.sh.
- [ ] T014 Update templates/pr_body.md.tmpl with traceability sections.

## Phase 3.4: Integration
- [ ] T015 Implement GitHub PR mutations via REST/GraphQL in src/render_pr.py.
- [ ] T016 Update consolidated issue labels and checklist in src/null_severity_issue.sh.
- [ ] T017 Emit structured logging and annotations in src/sentinel.sh.
- [ ] T018 Validate self-update workflow in src/self_update.py.

## Phase 3.5: Polish
- [ ] T019 [P] Unit tests for logging and annotation formatting in tests/unit/test_logging.py.
- [ ] T020 Performance regression test large composer.lock updates in tests/perf/test_large_lockfile.sh.
- [ ] T021 [P] Update docs/composer-sentinel-spec-v3.md with new observability outputs.
- [ ] T022 Refresh templates/pr_body.md.tmpl examples to match telemetry changes.
- [ ] T023 Validate `.github/workflows/release.yml` still publishes the combined Docker image.

## Dependencies
- Tests (T004-T007) before implementation (T008-T018)
- T003 must complete before branch-dependent work (T008, T013, T015).
- T010 blocks template updates (T014, T022) until schema changes are locked.
- T015 depends on run summary rendering in T009.
- Implementation before polish (T019-T023).

## Parallel Example
```
# Launch T004-T007 together:
Task: "Contract test composer audit parsing in tests/contract/test_composer_audit.sh"
Task: "Integration test durable PR body update in tests/integration/test_pr_body_update.py"
Task: "Integration test unknown severity issue lifecycle in tests/integration/test_unknown_severity.py"
Task: "Unit test policy validation CLI in tests/unit/test_policy_validation.py"
```

## Notes
- Guard security-only scope; flag any task that expands beyond Composer advisories or abandoned packages.
- Ensure durable PR maintenance and policy/schema updates are explicit tasks, not implicit assumptions.
- [P] tasks = different files, no dependencies
- Verify tests fail before implementing
- Commit after each task
- Avoid: vague tasks, same file conflicts

## Task Generation Rules
*Applied during main() execution*

1. **From Contracts**:
   - Each contract file → contract test task [P]
   - Each endpoint → implementation task
   
2. **From Data Model**:
   - Each entity → model creation task [P]
   - Relationships → service layer tasks
   
3. **From User Stories**:
   - Each story → integration test [P]
   - Quickstart scenarios → validation tasks

4. **Ordering**:
   - Setup → Tests → Models → Services → Endpoints → Polish
   - Dependencies block parallel execution

5. **Constitution Alignment**:
   - Add tasks for durable security PR maintenance and production branch syncing.
   - Schedule updates to `.github/composer-sentinel.yml`, schemas/policy.schema.json, and templates/pr_body.md.tmpl when behavior changes.
   - Include observability tasks that keep PR bodies, logs, and issues audit-ready.

## Validation Checklist
*GATE: Checked by main() before returning*

- [ ] Security-only scope enforced (no non-security Composer updates planned)
- [ ] Durable security PR branch creation and sync tasks included
- [ ] Policy, schema, and template updates scheduled
- [ ] Observability/logging and unknown severity escalation tasks present
- [ ] All tests precede implementation tasks
- [ ] Task list includes running and documenting the regression suite (`pytest .tests/unit`, `pytest .tests/integration`, `bats .tests/contract`, `bash .tests/perf/test_large_lockfile.sh`) before opening a PR
- [ ] Change log entry (with next sequential version) included prior to merge
- [ ] Parallel tasks truly independent
- [ ] Each task specifies exact file path
- [ ] No task modifies same file as another [P] task
