<!--
Sync Impact Report
Version change: 1.3.0 → 1.4.0
Modified principles (old → new):
- Development Workflow & Quality Gates: Added mandatory change log entry requirement per request.
Added sections: None
Removed sections: None
Templates requiring updates:
- ✅ .specify/templates/plan-template.md
- ✅ .specify/templates/spec-template.md
- ✅ .specify/templates/tasks-template.md
Follow-up TODOs: Highlight required test commands and change log workflow in contributor onboarding materials.
-->
# Composer Sentinel Constitution

## Terminology

- **Source Repository**: The `truecms/composer-sentinel` project (this repository). It contains the Sentinel action code, Docker image definition, documentation, and governance assets.
- **Target Repository**: Any external repository that consumes the Sentinel action. Target repositories host Composer applications, supply policy files, and run the Sentinel and automerge workflows.
- **Consumer** and **Target** are interchangeable; both refer to the repository integrating Sentinel. When documentation references "this repository" or "source repository," it refers to the Source Repository defined above.

## Core Principles

### I. Security-Only Remediation
- MUST limit automated Composer changes to vulnerabilities reported by `composer audit` or abandoned-package signals that can be resolved automatically.
- MUST surface any policy exclusion that leaves a vulnerability unpatched in the PR body with a justification sourced from `.github/composer-sentinel-settings.yml` (or the legacy `.github/composer-sentinel.yml` until migration completes).
- MUST create or update the consolidated "unknown severity" issue before treating advisories with `severity: null` as handled.

Rationale: The project exists to remediate security risk without widening scope; every change must be defensible as a security intervention.

### II. Durable Security PR Flow
- MUST operate through a single durable security PR branch that matches the configured prefix, reusing it when one already exists.
- MUST rebase or merge from the configured production branch before modifying lockfiles so the security PR reflects deployable state.
- MUST keep the default branch immutable; all Composer lockfile writes occur only on the durable PR branch.

Rationale: A single, continually updated PR keeps reviewers focused, preserves audit history, and prevents accidental direct pushes to protected branches.

### III. Policy Traceability
- MUST treat `.github/composer-sentinel-settings.yml` as the canonical policy, validating it against the repository schema before each run (and accept `.github/composer-sentinel.yml` while migration overlap persists).
- MUST document policy-driven decisions in machine-readable PR body sections, including advisories skipped, updated, or blocked.
- MUST evolve the policy schema and reference documentation in the same pull request when behavior changes.

Rationale: Transparent linkage between automation, configuration, and documentation enables maintainers to audit and trust Sentinel actions.

### IV. Always-Green Automation
- MUST exit workflows successfully, even when blockers occur, while emitting actionable warnings that describe required human follow-up.
- MUST prevent partial updates by validating Composer operations before pushing and rolling back when integrity checks fail.
- MUST log clear remediation guidance for blockers (e.g., merge conflicts, policy violations, rate limits) so on-call responders can act quickly.

Rationale: Scheduled automation must never redline CI; instead it reports precise next actions while keeping pipelines unblocked.

### V. Auditable Observability
- MUST emit structured logs summarizing resolved, outstanding, and skipped advisories in both stdout and the PR body.
- MUST synchronize issue and PR metadata (labels, checklists, annotations) so security status is visible without re-running the action.
- MUST preserve historical decisions by appending run summaries to the durable PR body rather than overwriting prior context.

Rationale: Comprehensive, durable telemetry allows stakeholders to audit security posture without rerunning Composer Sentinel.

## Operational Constraints

Composer Sentinel is delivered as a Docker-based GitHub Action with `sentinel` and `automerge` entrypoints. The project MUST maintain:

- A single container image that serves both entrypoints, keeping release automation and caching simple.
- Compatibility with GitHub-hosted Ubuntu runners and offline-approved runners by limiting network access to Composer registries and GitHub APIs.
- A strict JSON schema under `schemas/` that fails fast when policy files change shape or include unsupported keys.
- Documentation templates (PR body, issue body, policy comments) that remain self-explanatory and align with the current schema.
- Composer version checks that enforce Composer ≥ 2.8.0 before attempting updates.
- Container registry authentication that uses GitHub Actions secrets/variables (never policy files) so both Source and Target repositories can log into Docker registries before pulling Sentinel images, preventing anonymous rate limits.
- GitHub Actions workflows MUST invoke version-controlled scripts rather than embedding inline shell, Python, or JavaScript snippets. Add reusable automation to the repository and call the script from the workflow step.
- Continuous integration MUST lint YAML assets (including `.github/workflows/`) before merge to prevent invalid automation configs.

## Development Workflow & Quality Gates

- `/specs/[feature]/spec.md` MUST capture business intent without prescribing implementation, and every ambiguity MUST be marked before planning begins.
- `/specs/[feature]/plan.md` MUST perform an initial Constitution Check that confirms alignment with all five principles before any research tasks proceed.
- Tests generated from `/specs/[feature]/plan.md` and `/specs/[feature]/contracts/` MUST be written and allowed to fail before implementation (strict TDD).
- Task plans MUST schedule updates to `.github/composer-sentinel-settings.yml` (including the legacy `.github/composer-sentinel.yml` when still present), PR templates, and issue templates whenever behaviors change.
- Any change that affects automation outputs MUST include updated fixtures or golden files demonstrating the new behavior.
- `CHANGELOG.md` MUST receive a new semantically versioned entry (newest first, starting at 1.0.0 and incrementing with every completed feature or change) for every merged implementation; contributors MUST update it as part of the feature completion workflow.
- Before opening or updating a pull request, contributors MUST run the full local regression suite (`pytest .tests/unit`, `pytest .tests/integration`, `bats .tests/contract`, `bash .tests/perf/test_large_lockfile.sh`) and record the commands and outcomes in the PR description.
- Pull requests MUST be created via the GitHub CLI (`gh pr create`) or the gh MCP integration after the branch is pushed; manual GitHub UI creation is disallowed for constitutionally-governed changes.
- Every user request handled by the assistant MUST be captured in `CHANGELOG.md`, incrementing versions sequentially (`1.0.0` through `1.0.9`, then `1.1.0`, etc.), with the newest entry at the top and the logged description referencing the handled request.

## Governance

1. Amendments require a pull request that updates this constitution, references affected principles, and links to impacted specs, plans, or tasks.
2. Versioning follows semantic rules:
   - Bump MAJOR when removing or redefining principles or governance obligations.
   - Bump MINOR when adding a new principle or expanding mandatory guidance.
   - Bump PATCH for clarifications that do not alter obligations.
3. Ratification occurs once maintainers approve and merge the PR updating this file; Last Amended reflects the merge date.
4. Compliance reviews run at least once per quarter and before each tagged release; findings MUST be logged in the durable PR or an issue.
5. All dependent templates and runtime guidance MUST be updated within the same PR as the constitution change.
6. Never change `docs/composer-sentinel-spec-v3.md` file unless explicitly asked by the user.

**Version**: 1.4.0 | **Ratified**: 2025-09-27 | **Last Amended**: 2025-10-05
