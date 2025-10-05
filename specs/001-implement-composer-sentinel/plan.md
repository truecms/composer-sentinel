# Implementation Plan: Composer Sentinel Security Automation

**Branch**: `001-implement-composer-sentinel` | **Date**: 2025-09-27 | **Spec**: [/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/spec.md](/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/spec.md)
**Input**: Implement Composer Sentinel GitHub Action as described in docs/composer-sentinel-spec-v3.md

## Execution Flow (/plan command scope)
```
1. Load feature spec from Input path
   → Spec located at /Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/spec.md
2. Fill Technical Context (scan for NEEDS CLARIFICATION)
   → No outstanding NEEDS CLARIFICATION markers found in the spec
   → Project identified as single Docker-based action targeting GitHub Actions runners
3. Fill the Constitution Check section based on the constitution document
   → All five principles mapped to plan deliverables below
4. Evaluate Constitution Check section below
   → All gates satisfied, no violations detected; Complexity Tracking not required
   → Progress Tracking updated: Initial Constitution Check PASS
5. Execute Phase 0 → research.md
   → Resolved branching, schema validation, observability, exit strategy, escalation design
6. Execute Phase 1 → data-model.md, contracts/, quickstart.md, update-agent context
   → Generated entity model, action/API contracts, quickstart guide; ran update-agent script
7. Re-evaluate Constitution Check section
   → Principles still satisfied post-design; Progress Tracking updated: Post-Design Constitution Check PASS
8. Plan Phase 2 → Document task generation strategy aligned with constitution
9. STOP - Ready for /tasks command
```

**IMPORTANT**: The /plan command STOPS at step 7. Phases 2-4 are executed by other commands:
- Phase 2: /tasks command creates tasks.md
- Phase 3-4: Implementation execution (manual or via tools)

## Summary
Deliver a Docker-based GitHub Action (`sentinel` + `automerge`) that performs security-only Composer remediations via a durable security PR, validates the repository policy schema, keeps workflows green with actionable warnings, and maintains audit-ready observability (structured logs, release-notes-enriched PR tables, security-prefixed PR titles, Docker-authenticated image pulls, consolidated unknown-severity issue). Approach: single image with shared entrypoint, rebase-first branch hygiene, strict JSON Schema validation for `.github/composer-sentinel-settings.yml` (while keeping `.github/composer-sentinel.yml` backward compatible), warning-first failure handling, GitHub Actions-based registry authentication, append-only reporting surfaces, policy-driven Git author configuration (defaulting to the existing `COMPOSER_SENTINEL_TOKEN` secret), and early-exit detection when an existing durable PR is already open.

## Technical Context
**Language/Version**: Bash (POSIX) + Python 3.11 scripts within Docker; Composer ≥ 2.8.0  
**Primary Dependencies**: Composer CLI, git 2.x, jq 1.6, yq 4.x, GitHub REST/GraphQL APIs  
**Storage**: Git repository; no external data stores  
**Testing**: Bats for shell behaviour, pytest for Python helpers, GitHub Action workflow-driven integration tests  
**Target Platform**: GitHub Actions Ubuntu runners (hosted) and approved offline runners  
**Project Type**: single (Docker-based automation)  
**Performance Goals**: Complete scheduled run within 10 minutes; keep PR updates batched into single commit per run  
**Constraints**: Security-only scope, zero-exit workflows, production branch sync via rebase, schema validation enforced  
**Scale/Scope**: Supports Composer projects up to thousands of dependencies with weekly scheduled runs across multiple repositories

## Constitution Check
*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- [x] Security-Only Remediation: Plan confines updates to Composer advisories/abandoned packages and records exclusions in durable PR summaries.
- [x] Durable Security PR Flow: Reuse `deps/*` branch, rebase from production before lockfile changes, never touch default branch directly.
- [x] Policy Traceability: Schema-first validation of `.github/composer-sentinel-settings.yml` (with legacy `.github/composer-sentinel.yml` fallback), synchronized documentation/templates, appendable run summaries.
- [x] Always-Green Automation: Workflows exit zero with warning annotations for blockers; rollback safeguards written before implementation; Sentinel warns (instead of failing) when registry credentials are absent while explaining rate-limit impacts for Source and Target repositories and short-circuits when the durable PR already exists.
- [x] Auditable Observability: Structured stdout + PR body tables (now including release notes and advisory links) + security-prefixed titles + container-auth status + consolidated issue ensure historical trail without reruns.

## Project Structure

### Documentation (this feature)
```
specs/001-implement-composer-sentinel/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── automerge-action-contract.yml
│   ├── sentinel-action-contract.yml
│   └── unknown-severity-issue-contract.md
└── tasks.md              # generated by /tasks command (future)
```

### Source Code (repository root)
```
actions/
├── sentinel/action.yml
└── automerge/action.yml

Dockerfile
entrypoint.sh

src/
├── sentinel.sh
├── automerge.sh
├── renovate_guard.sh
├── null_severity_issue.sh
├── render_pr.py
├── validate_policy.py
└── self_update.py

schemas/
└── policy.schema.json

templates/
└── pr_body.md.tmpl

.tests/
├── contract/
├── integration/
└── unit/

.github/
└── workflows/
    ├── composer-sentinel.yml
    ├── composer-sentinel-automerge.yml
    └── release.yml

AGENTS.md
```

**Structure Decision**: Single Docker-based action project rooted at repository base with shared `src/` scripts, schema/templates directories, and `.tests/` tree for Bats/pytest suites.

## Phase 0: Outline & Research
1. Resolved branch hygiene, schema validation strictness, observability surfaces, warning-based exit strategy, and unknown severity escalation via consolidated issue (see research.md).
2. Technology-focused follow-ups: none required; decision records captured for Docker image design, Composer requirements, and GitHub API usage.
3. research.md consolidates decisions with rationale and discarded alternatives; no outstanding NEEDS CLARIFICATION items remain.

**Output**: [/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/research.md](/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/research.md)

## Phase 1: Design & Contracts
1. Extracted entities (SentinelRun, DurableSecurityPullRequest, Policy, UnknownSeverityIssue, etc.) with fields/relationships in data-model.md.
2. Authored contracts for sentinel run API expectations, automerge workflow, and unknown severity issue format under `contracts/`.
3. Integration/contract tests to be generated later will target these schemas; no implementation yet.
4. Derived integration scenarios from user stories for quickstart validation.
5. Ran `.specify/scripts/bash/update-agent-context.sh codex` to capture technology footprint in AGENTS.md (will re-run post-adjustments as needed during implementation).
6. Documented operator workflow in quickstart.md covering setup, validation, troubleshooting.

**Output**:
- Data model: [/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/data-model.md](/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/data-model.md)
- Contracts: `/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/contracts/`
- Quickstart: [/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/quickstart.md](/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/quickstart.md)
- Agent context: [/Users/ivan/websites/sites/composer-sentinel/AGENTS.md](/Users/ivan/websites/sites/composer-sentinel/AGENTS.md)

## Phase 2: Task Planning Approach
*This section describes what the /tasks command will do - DO NOT execute during /plan*

**Task Generation Strategy**:
- Load `/specs/001-implement-composer-sentinel/plan.md` and referenced design artifacts.
- For each contract (sentinel, automerge, unknown severity issue), create failing contract tests and implementation tasks.
- For each entity in data model, schedule model/service work (e.g., sentinel run lifecycle, policy validator, logging renderer).
- For each quickstart scenario, generate integration test tasks validating durable PR updates, unknown severity escalation, always-green workflow behaviour.
- Schedule new tasks to capture release-note enrichment, PR title automation, Docker registry authentication, and durable PR skip logic: failing tests for the dependency summary table, registry login helpers, branch/PR detection, renderer/title updates, and template adjustments aligned with Constitution V observability expectations.
- Include tasks for schema evolution, template updates, and documentation refresh per Constitution III.

**Ordering Strategy**:
1. Environment + Docker image scaffolding
2. Contract and integration tests (fail-first) for sentinel/automerge/issue handling
3. Implementation of sentinel core → policy validation → observability outputs → unknown severity issue
4. Automerge workflow logic
5. Self-update capability and release workflow updates
6. Polish: logging, performance guardrails, docs sync
- Mark `[P]` for tasks touching disjoint files (e.g., sentinel vs automerge scripts) once dependencies satisfied.

**Estimated Output**: 40-44 ordered tasks in `tasks.md`, including explicit security-only, observability, and policy traceability checks.

**IMPORTANT**: This phase is executed by the /tasks command, NOT by /plan

## Phase 3+: Future Implementation
*These phases are beyond the scope of the /plan command*

**Phase 3**: Task execution (/tasks command creates tasks.md)  
**Phase 4**: Implementation (execute tasks.md following constitutional principles)  
**Phase 5**: Validation (run tests, execute quickstart.md, performance validation)

## Complexity Tracking
*No constitutional deviations identified; table intentionally left empty.*

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|

## Progress Tracking
*This checklist is updated during execution flow*

**Phase Status**:
- [x] Phase 0: Research complete (/plan command)
- [x] Phase 1: Design complete (/plan command)
- [x] Phase 2: Task planning complete (/plan command - describe approach only)
- [ ] Phase 3: Tasks generated (/tasks command)
- [ ] Phase 4: Implementation complete
- [ ] Phase 5: Validation passed

**Gate Status**:
- [x] Initial Constitution Check: PASS
- [x] Post-Design Constitution Check: PASS
- [x] All NEEDS CLARIFICATION resolved
- [x] Complexity deviations documented (none identified)

---
*Based on Constitution v1.0.0 - See `/memory/constitution.md`*
