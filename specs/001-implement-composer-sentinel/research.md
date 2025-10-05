# Research: Composer Sentinel Security Automation

## Decision: Single Docker image with dual entrypoints
- **Rationale**: Aligns with spec guidance to keep maintenance simple while providing `sentinel` and `automerge` flows through one container image and shared caching.
- **Alternatives Considered**:
  - Separate images per entrypoint — rejected due to duplicated build costs and diverging environments.
  - Composite actions wrapping shell scripts — rejected because we need deterministic Docker runtime for Composer, git, and yq availability.

## Decision: Durable security PR branch management via rebase-first strategy
- **Rationale**: Constitution mandates rebasing from production before lockfile updates; rebasing preserves linear history and avoids merge commits that complicate audit trails.
- **Alternatives Considered**:
  - Merge-from-production each run — increases merge noise and complicates auto-merge safety checks.
  - Force-push without sync — risks diverging from deployed code and violating Constitution II.

## Decision: Treat `.github/composer-sentinel-settings.yml` as source of truth (legacy `.github/composer-sentinel.yml` remains backward compatible) validated by JSON Schema
- **Rationale**: Constitution III requires schema validation and synchronized documentation; JSON Schema (draft 2020-12) already described in spec and supports strict `additionalProperties: false` enforcement.
- **Alternatives Considered**:
  - Manual YAML parsing without schema — risks drift between code and policy documentation.
  - Embedding defaults in action inputs only — fails to document policy decisions in repository.

## Decision: Structured observability outputs (stdout table + PR body append)
- **Rationale**: Constitution V requires durable run summaries; combining console logging and PR body append ensures auditability without reruns.
- **Alternatives Considered**:
  - Overwriting PR body per run — loses historical context.
  - Storing logs only in artifacts — inaccessible to reviewers without downloads.

## Decision: Workflow exit strategy uses warnings for blockers
- **Rationale**: Constitution IV requires always-green automation; we surface actionable `::warning::` annotations while exiting zero.
- **Alternatives Considered**:
  - Failing workflow on conflicts — violates always-green requirement.
  - Silent skip on conflicts — hides required human action.

## Decision: Unknown severity escalation via consolidated issue
- **Rationale**: Spec mandates single high-priority issue updated per run; consolidating prevents alert fatigue while maintaining traceability.
- **Alternatives Considered**:
  - Creating new issue per run — noisy and harder to track resolution.
  - Logging only without issue — fails FR-006 and Constitution I.

## Open Questions / Follow-ups
- None; specification and constitution resolve scope, branch strategy, schema expectations, and observability requirements.
