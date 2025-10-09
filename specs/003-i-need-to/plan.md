# Implementation Plan: Sentinel AI Patch Recovery

**Branch**: `003-i-need-to` | **Date**: October 7, 2025 | **Spec**: [`specs/003-i-need-to/spec.md`](./spec.md)
**Input**: Feature specification from `/specs/003-i-need-to/spec.md`

## Execution Flow (/plan command scope)
```
1. Load feature spec from Input path
   → If not found: ERROR "No feature spec at {path}"
2. Fill Technical Context (scan for NEEDS CLARIFICATION)
   → Detect Project Type from file system structure or context (web=frontend+backend, mobile=app+api)
   → Set Structure Decision based on project type
3. Fill the Constitution Check section based on the content of the constitution document.
4. Evaluate Constitution Check section below
   → If violations exist: Document in Complexity Tracking
   → If no justification possible: ERROR "Simplify approach first"
   → Update Progress Tracking: Initial Constitution Check
5. Execute Phase 0 → research.md
   → If NEEDS CLARIFICATION remain: ERROR "Resolve unknowns"
6. Execute Phase 1 → contracts, data-model.md, quickstart.md, agent-specific template file (e.g., `CLAUDE.md` for Claude Code, `.github/copilot-instructions.md` for GitHub Copilot, `GEMINI.md` for Gemini CLI, `QWEN.md` for Qwen Code or `AGENTS.md` for opencode).
7. Re-evaluate Constitution Check section
   → If new violations: Refactor design, return to Phase 1
   → Update Progress Tracking: Post-Design Constitution Check
8. Plan Phase 2 → Describe task generation approach (DO NOT create tasks.md)
9. STOP - Ready for /tasks command
```

**IMPORTANT**: The /plan command STOPS at step 7. Phases 2-4 are executed by other commands:
- Phase 2: /tasks command creates tasks.md
- Phase 3-4: Implementation execution (manual or via tools)

## Summary
Sentinel will hand Composer patch failures to a new Python-based AI helper that researches updated patches, applies safe Composer adjustments within version guardrails, retries once, and records structured evidence in both a JSONL investigation log and the GitHub Actions summary. The workflow remains green, logs every automated change, and documents findings for maintainers.

## Technical Context
**Language/Version**: Python 3.11 (Docker base image)  
**Primary Dependencies**: OpenAI HTTP client (new), existing Sentinel orchestration scripts (`sentinel.sh`, `sentinel_sync.py`, `render_pr.py`)  
**Storage**: Ephemeral JSONL log in `$RUNNER_TEMP` (no persistent datastore)  
**Testing**: `pytest` for Python helpers, `bats` for shell scripts, plus mandated regression suite (`pytest .tests/unit`, `pytest .tests/integration`, `bats .tests/contract`, `bash .tests/perf/test_large_lockfile.sh`)  
**Target Platform**: GitHub Actions Ubuntu runners running the Sentinel Docker image  
**Project Type**: Single-project action repository  
**Performance Goals**: Complete AI investigation and retry inside existing Sentinel step budget (<5 minutes total)  
**Constraints**: Maintain major-version guardrails, always-green workflow behaviour, comprehensive logging for every automated change  
**Scale/Scope**: Applies to every Sentinel run across consuming repositories (multiple failures per workflow possible)

## Constitution Check
*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- [x] Security-Only Remediation: AI helper only adjusts Composer patches tied to security/advisory failures and documents exclusions in durable PR summaries.
- [x] Durable Security PR Flow: All retries and lockfile edits remain on the existing durable security branch workflow orchestrated by Sentinel.
- [x] Policy Traceability: Plan updates policy documentation, schemas, and PR body templates alongside AI behaviour so policy-driven decisions stay auditable.
- [x] Always-Green Automation: Rate-limit retries and manual fallback recommendations ensure workflow success status with actionable warnings.
- [x] Auditable Observability: JSONL investigation log plus Action Summary template make findings reviewable without rerunning Sentinel.
- [x] Pre-PR Test Run: Plan commits to executing and reporting the full regression suite before opening the implementation PR.
- [x] Change Log Logging: Plan schedules a new top-of-file `CHANGELOG.md` entry bumping version to 1.0.3 covering AI patch recovery.

## Project Structure

### Documentation (this feature)
```
specs/003-i-need-to/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── ai-investigation-log.schema.json
│   └── action-summary-template.md
└── tasks.md          # generated later by /tasks
```

### Source Code (repository root)
```
src/
├── sentinel.sh
├── sentinel_sync.py
├── composer_audit.py
├── render_pr.py
├── self_update.py
├── automerge.sh
└── ai_patch_recovery.py   # new helper introduced by this feature

tests/
├── unit/
├── integration/
└── contract/

templates/
└── pr_body.md.tmpl
```

**Structure Decision**: Single-project action repository; the new `ai_patch_recovery.py` helper integrates with existing Sentinel orchestration scripts and extends the existing Python + shell test suites.

## Phase 0: Outline & Research
1. Research completed (`research.md`) documenting:
   - Python helper orchestration choice for AI recovery.
   - JSONL investigation log format and storage location.
   - Structured AI prompt with explicit allowances/prohibitions and evidence requirements.
   - Retry policy for OpenAI rate limits (two attempts with exponential backoff).
   - Composer-driven patch removal strategy and changelog bump (target `1.0.3`).
2. No outstanding `[NEEDS CLARIFICATION]` markers remain in the spec.
3. Outputs now inform Phase 1 design artefacts and future task decomposition.

**Output**: `/specs/003-i-need-to/research.md`

## Phase 1: Design & Contracts
1. Documented runtime entities and relationships in `data-model.md` (session lifecycle, investigation steps, patch adjustment candidates, action summary snapshot).
2. Authored artefacts in `contracts/`:
   - `ai-investigation-log.schema.json` (JSON Schema for each log entry).
   - `action-summary-template.md` (Markdown structure for GitHub Actions summary output).
3. Prepared `quickstart.md` with verification steps covering AI-enabled and no-key scenarios.
4. Contract & test planning:
   - Add JSON schema validation and summary renderer tests (expected to fail until implementation).
   - Integration tests for successful retry, manual-needed fallback, and missing API key paths.
5. Updated agent context via `.specify/scripts/bash/update-agent-context.sh codex`, capturing Python 3.11, OpenAI client usage, and JSONL logging conventions for Codex guidance.

**Output**: `data-model.md`, `contracts/`, `quickstart.md`, refreshed Codex context (`AGENTS.md`).

## Phase 2: Task Planning Approach
*This section describes what the /tasks command will do - DO NOT execute during /plan*

**Task Generation Strategy**:
- Load `.specify/templates/tasks-template.md` as the base structure.
- Derive contract test tasks from the JSON schema and summary template (add validation & renderer tests first).
- Map each entity and state transition from `data-model.md` to implementation tasks (session orchestration, logging writer, retry control, summary publisher).
- Create integration test tasks for the three core scenarios (AI success, manual-needed, AI skipped due to missing key).
- Include documentation and changelog tasks (CHANGELOG 1.0.3 update, README/action summary reference updates, policy documentation updates).

**Ordering Strategy**:
- Strict TDD: write failing contract/integration tests before implementing helper logic.
- Dependency sequencing: establish logging/session models before retry orchestration before shell entrypoint integration.
- Mark `[P]` for parallelizable tasks touching independent files (e.g., schema tests vs. summary renderer tests).

**Estimated Output**: Approximately 28 ordered tasks in `specs/003-i-need-to/tasks.md`.

## Phase 3+: Future Implementation
*These phases are beyond the scope of the /plan command*

**Phase 3**: Task execution (/tasks command creates tasks.md)  
**Phase 4**: Implementation (execute tasks.md following constitutional principles)

## Progress Tracking
- **2025-10-09** – Regression suite executed post-implementation:
  - `pytest .tests/unit` ✅
  - `pytest .tests/integration` ✅
  - `bats .tests/contract` ✅
  - `bash .tests/perf/test_large_lockfile.sh` ✅
- **2025-10-09** – Multi-arch smoke tests (Docker Desktop):
  - `linux/amd64` (`composer-sentinel:amd64-test`) – `sentinel-request.json` contract run returned durable PR summary without errors.
  - `linux/arm64` (`composer-sentinel:arm64-test`) – matching contract run succeeded with identical output.

## ARM Runner Enablement Blueprint (October 2025)
**Objective**: Extend Composer Sentinel to run natively on GitHub Actions `ubuntu-24.04-arm64` runners and guide consuming projects to adopt the multi-architecture flow without breaking existing AMD64 automation.

### Repository Strategy
1. **Dependency Audit** – Catalogue Docker base layers, Python wheels, and shell utilities for ARM64 support; document any blockers in `research.md` and define mitigation (compile from source, swap packages, or gate features).
2. **Multi-Arch Image Build** – Introduce `docker buildx` workflow updates so the Sentinel image publishes `linux/amd64` and `linux/arm64` variants with consistent tags, retaining reproducible pinning in the root `Dockerfile`.
3. **Workflow Matrix Expansion** – Update internal CI to run unit/integration suites on both architectures and capture comparative runtime metrics for future optimisation notes.
4. **Runtime Validation** – Execute smoke tests on ARM runners (patch recovery path, composer retry loop, OpenAI dry-run) and record findings in `research.md` and `quickstart.md` so operators know expected behaviours.
5. **Release & Observability** – Add changelog and documentation callouts describing the multi-arch rollout, including troubleshooting guidance for ARM-specific dependency quirks.
6. **Agent Prompt Alignment** – Update `.codex/prompts/sentinel_embed.md` to instruct Codex to prefer ARM-based GitHub Actions runners when recommending or generating workflow snippets.

### Target Project Strategy
1. **Template Updates** – Modify `examples/workflows/composer-sentinel*.yml` so adopter repositories can opt into the same runner matrix (default AMD64 + optional ARM64 job) with clear environment variable expectations.
2. **Adoption Playbook** – Document rollout steps for downstream projects (matrix toggle, cache key shims, fallbacks) inside `quickstart.md` and `docs/composer-sentinel-spec-v3.md` so maintainers can schedule migrations confidently.
3. **Monitoring Hooks** – Recommend tagging durable PRs or workflow summaries with architecture metadata to spot divergence between AMD64 and ARM64 runs during the staged rollout.
4. **Feedback Loop** – Capture ARM migration issues surfaced by target projects in `specs/003-i-need-to/research.md` and incorporate mitigations into subsequent Sentinel releases.
