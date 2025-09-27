# Feature Specification: Composer Sentinel Security Automation

**Feature Branch**: `002-check-docs-composer`  
**Created**: 2025-09-27  
**Status**: Draft  
**Input**: User description: "Check docs/composer-sentinel-spec-v3.md for implementation details and update existing files in place, Don't modify docs/composer-sentinel-spec-v3.md file"

## Execution Flow (main)
```
1. Scheduled workflow kicks off Composer Sentinel on the repository default branch.
   → Action validates policy file location and eligibility for security-only operation.
2. Sentinel audits Composer dependencies using configuration-defined thresholds.
   → Filters out packages that policy excludes and notes any abandoned packages per policy.
3. If vulnerabilities remain, Sentinel prepares or refreshes a single durable security PR.
   → Branch reuse honours configured prefix and synchronises with source branch when enabled.
4. Sentinel updates dependency constraints within allowed bump limits and documents results in the PR body.
   → Unknown-severity advisories trigger consolidated issue updates when policy requests it.
5. Renovate coexistence check runs before changes are pushed.
   → Warns or exits cleanly based on guard mode without failing the workflow run.
5.5. If runtime exceeds five minutes, update the consolidated GitHub issue and mark the run as an actionable failure while leaving the workflow green.
   → Sentinel flags the run as a failure so maintainers can investigate stalls promptly.
6. Auto-merge workflow evaluates Sentinel PR (and optional self-update PR) on a separate schedule.
   → Merges only when branch protection checks succeed and merge policy permits.
7. Workflows exit without error when no actionable security updates are found or when guarded conditions block action.
```

---

## Clarifications

### Session 2025-09-27
- Q: When a run breaches the five-minute budget, how should Composer Sentinel signal it? → A: Open or update a GitHub issue while keeping the workflow green.

## ⚡ Quick Guidelines
- Champion one durable security PR per repository; never open parallel update branches.
- Keep policy-driven behaviour transparent so maintainers can explain why packages were or were not touched.
- Prefer graceful exits over failing builds to preserve "always green" expectations.
- Surface ambiguous risk signals (unknown severity, abandoned packages) through human-visible channels.
- Respect coexistence with other automation such as Renovate to avoid conflicting updates.

---

## User Scenarios & Testing *(mandatory)*

### Primary User Story
As a security-conscious maintainer, I schedule Composer Sentinel so that security advisories are audited automatically and a standing pull request keeps our PHP dependencies patched without disrupting other automation.

### Acceptance Scenarios
1. **Given** a repository with a valid Composer Sentinel policy and vulnerable dependencies, **When** the scheduled Sentinel run executes, **Then** a single existing or new security PR is updated with allowed dependency bumps, contextual audit notes, and policy labels while the workflow reports success.
2. **Given** an open Sentinel security PR with all required status checks passing and auto-merge enabled in policy, **When** the auto-merge workflow runs, **Then** the PR is merged using the configured strategy and the workflow exits successfully.

### Edge Cases
- What happens when no actionable packages remain after filters? Sentinel reports "no action" and leaves PR state unchanged.
- How does system handle unknown-severity advisories? It maintains or creates a high-priority tracking issue when policy opts in; otherwise it logs the condition without failing the run.
- How should automation behave when Renovate activity is detected and guard mode is `block`? Sentinel exits without modifications and notes the guard intervention.
- What happens when a run exceeds five minutes? Sentinel opens or updates the consolidated GitHub issue while keeping the workflow green so maintainers can investigate.

---
## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: System MUST execute on a configurable schedule (and manual dispatch) without blocking other workflows.
- **FR-002**: System MUST validate the presence and shape of the Composer Sentinel policy file and honour all policy switches (strategy, max bump, include dev, severity threshold, abandoned handling).
- **FR-003**: System MUST focus exclusively on security advisories and abandoned package signals surfaced by `composer audit`, ignoring general updates.
- **FR-004**: System MUST reuse or create exactly one security pull request whose branch name begins with the configured prefix and must keep its metadata (title, labels, reviewers, draft state) aligned with policy.
- **FR-005**: System MUST synchronise the security branch with the designated source branch prior to dependency updates when policy `sync.enable` is true, using the specified rebase or merge strategy.
- **FR-006**: System MUST document update results by attaching audit context to the PR body and recording any blocked packages for human follow-up.
- **FR-007**: System MUST escalate advisories lacking severity via the issue workflow defined in policy, consolidating updates into a single issue when requested.
- **FR-008**: System MUST detect overlapping automation (e.g., Renovate) and follow policy-defined behaviour (`off`, `warn`, or `block`) without failing the GitHub Action.
- **FR-009**: System MUST provide a companion auto-merge workflow that locates Sentinel (and optional self-update) PRs and merges them only when branch protection checks report success and policy allows.
- **FR-010**: System MUST exit successfully when no actionable vulnerabilities remain or when blocking conditions (Renovate guard, missing policy under non-strict mode) prevent changes.
- **FR-011**: System MUST treat any Sentinel run exceeding five minutes as an actionable failure and open or update a consolidated GitHub issue while leaving the workflow green.

### Key Entities *(include if feature involves data)*
- **Composer Sentinel Policy**: YAML configuration that defines audit scope, update limits, PR behaviour, merge policy, self-update rules, guard settings, and sync preferences.
- **Security Update Pull Request**: Standing PR that carries dependency changes, audit summary, labels, and reviewers; reused across runs until merged.
- **Unknown Severity Issue**: Optional consolidated issue that tracks advisories lacking severity or requiring manual triage, created and updated per policy.
- **Auto-merge Workflow**: Scheduled job that monitors Sentinel (and optional self-update) PRs and merges them according to configured method and branch target.

---

## Review & Acceptance Checklist
*GATE: Automated checks run during main() execution*

### Content Quality
- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

### Requirement Completeness
- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous  
- [x] Success criteria are measurable
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

---

## Execution Status
*Updated by main() during processing*

- [x] User description parsed
- [x] Key concepts extracted
- [x] Ambiguities marked
- [x] User scenarios defined
- [x] Requirements generated
- [x] Entities identified
- [x] Review checklist passed

---
