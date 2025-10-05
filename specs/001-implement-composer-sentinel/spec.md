# Feature Specification: Composer Sentinel Security Automation

**Feature Branch**: `001-implement-composer-sentinel`  
**Created**: 2025-09-27  
**Status**: Draft  
**Input**: User description: "Implement Composer Sentinel GitHub Action as described in docs/composer-sentinel-spec-v3.md"

## Execution Flow (main)
```
1. Review docs/composer-sentinel-spec-v3.md to understand the end-to-end Composer Sentinel experience.
2. Confirm the request remains security-only; if broader scope appears, ERROR "Constitution breach: Sentinel handles security advisories only".
3. Capture unknowns or policy decisions as [NEEDS CLARIFICATION: question].
4. Define user scenarios that show scheduled runs, durable PR behaviour, and stakeholder visibility.
5. Translate scenarios into testable Functional Requirements covering policy, observability, and governance expectations.
6. Identify key entities (policy file, durable PR, escalation issue) and describe their responsibilities.
7. Run Review Checklist; if ambiguities remain, WARN "Spec has uncertainties".
8. Return SUCCESS when the specification is ready for planning.
```

---

## ⚡ Quick Guidelines
- ✅ Keep scope to security advisories or abandoned Composer packages; reject requests that widen beyond security fixes.
- ✅ Focus on business outcomes: predictable security remediation, durable PR workflow, policy traceability, and audit-ready reporting.
- ✅ Document how Sentinel keeps pipelines green while highlighting human follow-up items.
- 🔎 Capture logging, issue, and reporting expectations that support observability reviews.
- ❌ Avoid implementation details (languages, scripts, API calls).
- 👥 Written for security program owners, platform leads, and reviewers.

### Section Requirements
- **Mandatory sections**: Must be completed for every feature
- **Optional sections**: Include only when relevant to the feature
- When a section doesn't apply, remove it entirely (don't leave as "N/A")

### For AI Generation
When creating this spec from a user prompt:
1. **Mark all ambiguities**: Use [NEEDS CLARIFICATION: specific question] for any assumption you'd need to make
2. **Don't guess**: If the prompt doesn't specify something (e.g., escalation owner), mark it
3. **Think like a tester**: Every vague requirement should fail the "testable and unambiguous" checklist item
4. **Common underspecified areas**:
   - Policy defaults vs. tenant overrides
   - Branch protection expectations
   - Reporting cadence for unknown severity issues
   - Auto-merge safeguards and rollback strategy
   - Logging retention and auditability requirements

---

## User Scenarios & Testing *(mandatory)*

### Primary User Story
A DevSecOps engineer configures Composer Sentinel so their PHP repositories receive automated, security-only dependency updates through a single durable pull request that stays aligned with production while keeping CI green and stakeholders informed.

### Acceptance Scenarios
1. **Given** a repository with outstanding security advisories, **When** Sentinel runs on schedule, **Then** it updates the durable security PR with only the necessary lockfile changes, documents skipped items with policy references, and leaves CI green while flagging next steps.
2. **Given** a scheduled run encounters advisories with unknown severity, **When** Sentinel finishes, **Then** it creates or updates the consolidated escalation issue, annotates the durable PR, and includes remediation guidance without failing the workflow.
3. **Given** Sentinel upgrades one or more dependencies, **When** the durable PR body is updated, **Then** it appends a dependency update summary table that lists each package, shows previous → target versions, links to upstream release notes or changelog entries, and cites the relevant advisory identifiers.
4. **Given** Sentinel prepares a durable PR with dependency upgrades, **When** the branch is pushed, **Then** the PR title is formatted as `sec: Updated <package>@<version>, …` listing every updated package and target version so reviewers instantly understand the scope.
5. **Given** Sentinel runs inside a Target Repository that provides Docker registry credentials via GitHub Actions secrets, **When** the workflow pulls the Sentinel Docker image, **Then** it authenticates using those credentials, emits a warning if credentials are absent, and avoids anonymous rate limiting.
6. **Given** the durable security branch already exists and has an open pull request that matches the configured prefix, **When** Sentinel starts, **Then** it short-circuits before composer or git operations, logs that the durable PR is already active, and exits success without attempting new pushes.

### Edge Cases
- Sentinel runs when no advisories or abandoned packages exist.
- A policy exclusion prevents updating a vulnerable package while a human justification is required.
- Branch protections or merge conflicts block the durable PR from updating.
- Renovate or another automation tool is already operating in the repository.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: The system MUST run scheduled Composer audits and apply only vulnerability or abandoned-package remediations that satisfy the configured policy.
- **FR-002**: The system MUST maintain a single durable security pull request, keeping it rebased with the production branch before committing dependency updates.
- **FR-003**: The system MUST validate `.github/composer-sentinel-settings.yml` against the published schema and reject runs with invalid or unsupported configuration keys (Sentinel MUST continue to accept `.github/composer-sentinel.yml` while repositories migrate).
- **FR-004**: The system MUST publish structured summaries (resolved, outstanding, skipped advisories) in both the durable PR body and action logs for auditability.
- **FR-005**: The system MUST keep workflows green by surfacing actionable warnings instead of failing when blockers (policy conflicts, merge issues, rate limits) arise.
- **FR-006**: The system MUST create or update a consolidated unknown-severity issue with the prescribed labels, assignees, and run metadata.
- **FR-007**: The system MUST offer an optional auto-merge entrypoint that merges the durable PR only when required checks pass and branch protection allows it.
- **FR-008**: The system MUST support an optional self-update mode that keeps consumer workflows pinned to an approved major version of Composer Sentinel.
- **FR-009**: The system MUST render a detailed dependency update table in the durable PR body for each run, including package name, previous and target versions, advisory identifiers, Packagist (or source) links, and release notes or changelog URLs with a concise summary of highlights.
- **FR-010**: The system MUST set the durable PR title using the `sec:` prefix followed by a comma-separated list of `vendor/package` targets and their updated versions (e.g., `sec: Updated drupal/stage_file_proxy to v3.1.6, drupal/tfa to 3.5.1`).
- **FR-011**: The system MUST support a configurable Git author in `.github/composer-sentinel-settings.yml`, using the supplied account (name, email, optional token secret) for durable PR pushes so that downstream workflows trigger with full permissions; documentation MUST describe granting the actor write access and default to the existing `COMPOSER_SENTINEL_TOKEN` secret when no token is specified.
- **FR-012**: The policy MUST expose a `merge_policy.force` boolean that, when enabled, allows the automerge workflow to merge even if `allow_auto_merge` is false, with documentation stressing that this bypass is for controlled/emergency use.
- **FR-013**: Even when `merge_policy.force` is enabled, automerge MUST only proceed after all required status checks succeed; if Sentinel detects merge conflicts during rebase/sync it MUST skip the merge and open/append to a GitHub issue capturing the conflict details and required follow-up.
- **FR-012**: The system MUST authenticate to container registries using environment variables (`SENTINEL_DOCKER_REGISTRY`, `SENTINEL_DOCKER_USERNAME`, `SENTINEL_DOCKER_PASSWORD` or `SENTINEL_DOCKER_TOKEN`) supplied via GitHub Actions secrets in both Source and Target repositories, logging structured warnings when credentials are missing and documenting how to configure them.
- **FR-013**: The system MUST detect an existing durable security branch and open pull request that match the configured prefix and, when found, skip further Composer/git operations, emitting an informational notice instead of retrying the update loop.
- **FR-014**: The system MUST enrich GitHub Action summaries and durable PR sections with CVE identifiers, clickable advisory links, reported timestamps, and a single remediation table. That table MUST present the columns `Package`, `Advisory`, `CVE`, `Version`, `Severity`, and `Reported`, with the version column combining the from/to values via an arrow (e.g. `1.0.0 → 1.0.2`). Policy exclusions and manual-review advisories MAY appear in follow-on narrative sections, but MUST NOT introduce additional tables. Summary sections MUST hyperlink CVE and GHSA identifiers to the detected advisory URL and surface Drupal risk levels derived from advisory titles whenever Composer omits severity data.

### Key Entities *(include if feature involves data)*
- **Durable Security Pull Request**: A single, continuously updated PR (branch prefix `deps/…`) that contains Composer lockfile changes, run summaries, and policy decisions.
- **Composer Sentinel Policy File**: Repository-level YAML configuration that sets update strategy, exclusions, unknown-severity handling, Renovate guard mode, sync behaviour, and self-update preferences.
- **Unknown Severity Escalation Issue**: A consolidated GitHub issue that tracks advisories lacking severity data, including timestamps, impacted packages, and required follow-up owners.
- **Automation Workflows**: Scheduled `sentinel` and `automerge` actions that enforce security-only updates, maintain branch hygiene, and merge approved changes.
- **Remediation Summary Table**: Structured PR body section produced by `render_pr.py` (and initialised from `templates/pr_body.md.tmpl`) that aggregates per-package version changes in a single `Package | Advisory | CVE | Version | Severity | Reported` table, preserving advisory metadata (CVE, advisory link, reported timestamp, Drupal risk label) while eliminating duplicate dependency or policy tables.
- **Authorized Git Actor Configuration**: Policy-managed credentials (actor username/email + secret key reference) that Sentinel and Automerge use when pushing branches or opening PRs to ensure GitHub treats the events as user-originated.
- **PR Title Formatter**: Sentinel-run component that composes the `sec:` prefixed durable PR title from the resolved advisories list and updates GitHub metadata without overwriting human edits unless changes occurred.
- **Registry Credentials**: Environment-sourced Docker registry hostname and credentials that Sentinel consumes at runtime, stored as GitHub Actions secrets/variables in both Source and Target repositories to prevent anonymous image pulls.

---

## Review & Acceptance Checklist
*GATE: Automated checks run during main() execution*

### Content Quality
- [ ] No implementation details (languages, frameworks, APIs)
- [ ] Focused on user value and business needs
- [ ] Written for non-technical stakeholders
- [ ] All mandatory sections completed

### Requirement Completeness
- [ ] No [NEEDS CLARIFICATION] markers remain
- [ ] Requirements are testable and unambiguous  
- [ ] Success criteria are measurable
- [ ] Scope is clearly bounded
- [ ] Dependencies and assumptions identified

---

## Execution Status
*Updated by main() during processing*

- [ ] User description parsed
- [ ] Key concepts extracted
- [ ] Ambiguities marked
- [ ] User scenarios defined
- [ ] Requirements generated
- [ ] Entities identified
- [ ] Review checklist passed

---
