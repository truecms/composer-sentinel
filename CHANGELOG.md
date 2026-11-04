# Changelog

This document tracks notable changes to Composer Sentinel. Add new entries to the top of the file and increment semantic versions starting at 1.0.0 for each completed feature or change.

## [Unreleased]
### Fixed
- `mode.max_bump` now applies to every package the main `composer update` (and the section-aware `composer require` fallback) changes in `composer.lock`, including shared dependencies moved by `--with-all-dependencies`. A violating result is restored byte for byte and retried without `--with-all-dependencies`; if it still violates the policy the advisories are skipped with the rejected changes listed. Added or removed packages need `minor`/`major`; branch versions and moved source references need `major` (#67).
- A failed `composer audit` (unexpected exit code, timeout, transport error, empty or malformed JSON, invalid structure, or a vulnerable exit code without advisories) is no longer treated as "no advisories". A missing or malformed `composer.lock` (no `packages` list, a non-list `packages-dev`, or an entry without a valid name and version) also fails verification instead of being read as an empty lock (malformed-lock audit guard). The run's verification fails: lockfile changes are discarded, nothing is committed or pushed, known advisories stay unresolved, and `verification` is reported in the JSON output and job summary. Exit codes 0–3 remain supported (#67).
- Automerge no longer skips every PR when `required-checks` is set: the generated request does not carry a precomputed `checks_ok`, and required checks are evaluated live on the PR head. A failed or ineffective `pr.base` retarget, or a head/base that moves during evaluation, now stops the merge (#67).

### Changed
- Sentinel records its audit verification on the durable PR body as a hidden marker bound to the audited head SHA, and automerge merges only a head recorded as `passed`. Each run first replaces the record with a confirmed `pending` one (or stops with `pr.status: verification-blocked` before auditing when it cannot), so a failed or unpublished result never leaves an earlier `passed` record in place; automerge re-reads the record just before merging. After upgrading, an open durable PR is merged only once the next Sentinel run has recorded its verification (#67).
- Each release now publishes a prebuilt `ghcr.io/truecms/composer-sentinel` image via the new `publish-image.yml` workflow. Actions still build the Dockerfile per run: the repository is private, and Docker action images are pulled without credentials, so switching `action.yml` to the image requires a public package first.
- `composer update` and `composer require` run with `--no-install`; `composer audit --locked` runs once per phase.
- All subprocess calls have per-command timeouts (configurable via `SENTINEL_TIMEOUT_*`).
- Automerge reads required checks from paginated `GET /commits/{sha}/check-runs` instead of one request per check suite.
- Example workflows set `timeout-minutes` and a `concurrency` group.
- Runtime `apt-get` PHP install now logs a warning.
- Every entrypoint now validates the policy against `schemas/policy.schema.json` (shipped in the image with pinned `jsonschema`). By default each problem is a `::warning::` and the run continues with defaults; set `SENTINEL_POLICY_VALIDATION=error` (or the `policy-validation` input) to emit `::error` and exit 78. Invalid policies will fail the run by default starting in the next minor/major release.
- Wired `mode.min_severity`, `mode.strategy`, `mode.abandoned`, `filters.exclude_packages`, `filters.only_packages`, `pr.title`, `pr.labels`, `pr.draft` and `renovate_guard.*` into the runtime.
- The `renovate-guard-mode` input now defaults to empty so `renovate_guard.mode` from the policy applies; open Renovate PRs are detected by label and branch prefix.

### Removed
- Unused policy keys `self_update.*`, `sync.*`, `runtime.php.extensions` and `mode.strategy: lock-only`, the ignored `allow-self-update` input, and the unused `src/self_update.py`, `src/release_notes.py` and `templates/pr_body.md.tmpl`.
- README instructions for in-container `docker login` via `SENTINEL_DOCKER_*` (the image has no Docker CLI).

## [1.0.28] - 2026-10-15
### Changed
- Gated the moving major tag on a successful `Tests` run; `Tag Release` is now the only workflow that moves it (removed `update-major-tag.yml`).
- Pinned the Docker base image by digest, Python dependencies by version and hash, and GitHub Actions by commit SHA.
- Documented commit SHA pinning as the recommended consumer setup.

## [1.0.27] - 2026-03-10
### Changed
- Hardened Composer installer and yq binary downloads with signature and checksum verification.
- Added GitHub API URL validation with HTTPS enforcement, IP address blocking, and host allowlisting.
- Escaped workflow command messages to prevent delimiter injection via `%25`, `%0D`, `%0A` encoding.
- Switched transient request and signal files to randomised temporary-file patterns.
- Upgraded GITHUB_OUTPUT writes to multiline-safe heredoc delimiters.

## [1.0.26] - 2025-12-12
### Fixed
- Corrected auto-merge logic to strictly respect `branch_prefix` configuration, preventing unrelated PRs from being merged.

## [1.0.25] - 2025-12-12
### Fixed
- Corrected auto-merge logic to strictly respect `branch_prefix` configuration.

## [1.0.24] - 2025-11-14
### Changed
- Refined regex patterns in `composer-sentinel-settings.yml` to better match package names.

- Parent remediation: Introduced parent target mapping for audited packages, reverse dependency graph helpers, and Drupal meta‑package heuristics so Sentinel upgrades the most effective root‑level dependencies while respecting existing policy gates.
- Deterministic sorting: Enforced stable ordering for advisories, residuals, and parent candidates across selection and rendering to ensure repeatable output and titles on the 1.x line.
- Residuals summary and templates: Added a residuals summary by severity to the PR body and aligned section placeholders with renderer keys while retaining Policy Exclusions and Manual Review sections.
- Developer experience: Added local `make smoke` targets, `.actrc`, and related fixtures to simplify running Docker build and smoke tests locally without changing runtime behavior.

## [2.1.2] - 2025-12-12
### Fixed
- Corrected auto-merge logic to strictly respect `branch_prefix` configuration, preventing unrelated PRs from being merged.

## [2.1.1] - 2025-11-14

- Determinism (Phase 8): Enforced stable sorting for advisories, residuals, and parent candidates across selection and rendering to ensure repeatable output and titles.
- Deterministic PR metadata: Stable ordering for durable PR titles built from parent updates; sorted annotations/warnings in run sections.
- Reporting (Phase 9): Updated PR body template to include residuals summary and aligned section placeholders with renderer keys; retained Policy Exclusions and Manual Review sections.
- Documentation: Marked Phase 7–9 tasks complete in feature spec; no behavioral changes to automerge gating (residual advisories remain non‑blocking).

## [2.1.0] - 2025-11-13

- Determinism (Phase 8): Enforced stable sorting for advisories, residuals, and parent candidates across selection and rendering to ensure repeatable output and titles.
- Deterministic PR metadata: Stable ordering for durable PR titles built from parent updates; sorted annotations/warnings in run sections.
- Reporting (Phase 9): Updated PR body template to include residuals summary and aligned section placeholders with renderer keys; retained Policy Exclusions and Manual Review sections.
- Documentation: Marked Phase 7–9 tasks complete in feature spec; no behavioral changes to automerge gating (residual advisories remain non‑blocking).

## [2.0.2] - 2025-10-29

- Updated release tagging workflow to support multiple branches (1.x and 2.x).

## [2.0.1] - 2025-10-09

- Removed ARM64 support from GitHub Actions workflows.

## [2.0.0] - 2025-10-09

- Introduced AI-assisted patch recovery with logging and summary integration.
- Enhanced GitHub Actions workflows with multi-architecture support and performance metrics.
- Implemented multi-architecture support for yq installation in Dockerfile.
- Enhanced OpenAI client integration with fallback for missing dependency.
- Added AI patch recovery orchestrator, composer guardrail executor, and OpenAI client wrapper.
- Implemented AI prompt builder, logging utilities, and action summary renderer.
- Added action summary snapshot model, patch candidate serialisation, and investigation step serialisation.
- Implemented AI session serialisation and scaffolded AI recovery package skeleton.
- Added comprehensive test coverage for AI patch recovery scenarios.

## [1.0.22] - 2025-10-29

- Updated release tagging workflow to support multiple branches.

## [1.0.21] - 2025-10-29

- Added merge strategy configuration to entrypoint.
- Supported merge-by-default sync with fast-forward-only option.

## [1.0.20] - 2025-10-11

- Fixed sync operation to skip when durable base branch is missing.

## [1.0.19] - 2025-10-06

- Fixed config upgrade to skip untracked files.

## [1.0.18] - 2025-10-05

- Relocated policy template to examples directory.
- Switched default policy filename to `.github/composer-sentinel-settings.yml`.
- Introduced runtime fallback for legacy `.github/composer-sentinel.yml` path.
- Automated configuration upgrade PR creation when repositories still use the old filename.

## [1.0.17] - 2025-10-05

- Logged request workflow in constitution.

## [1.0.16] - 2025-10-05

- Required local regression suite before PR submission.
- Updated Sentinel table expectations in tests.
- Collapsed Sentinel advisory tables in PR body rendering.

## [1.0.15] - 2025-10-04

- Updated Drupal labeling and durable PR updates.

## [1.0.14] - 2025-10-04

- Documented enriched advisory metadata surfaces.

## [1.0.13] - 2025-10-04

- Enhanced advisory metadata in data model and specifications.
- Enriched composer audit metadata parsing.

## [1.0.12] - 2025-10-04

- Fixed composer audit parser to handle keyed advisories correctly.

## [1.0.11] - 2025-10-04

- Fixed sentinel sync workflow check.

## [1.0.10] - 2025-10-03

- Added CHANGELOG.md and updated documentation for workflow sync.

## [1.0.9] - 2025-10-03

- Added Composer Sentinel workflows for automerge and sync.

## [1.0.8] - 2025-10-03

- Added Composer Sentinel workflows for automerge and sync.

## [1.0.7] - 2025-10-03

- Enforced YAML linting for workflows.

## [1.0.6] - 2025-10-03

- Externalized sentinel sync script and updated constitution.

## [1.0.5] - 2025-10-03

- Fixed sentinel-sync inline script indentation.

## [1.0.4] - 2025-10-03

- Documented remote tag check for releases.

## [1.0.3] - 2025-10-03

- Added Composer Sentinel step summary (duplicate tag of v1.0.2).

## [1.0.2] - 2025-10-03

- Added Composer Sentinel step summary functionality.

## [1.0.1] - 2025-10-03

- Refactored ensure_branch function to accept base_branch parameter and updated related logic.
- Added integration test for policy PR base branch handling.

## [1.0.0] - 2025-10-03

- Established changelog with semantic version policy.
