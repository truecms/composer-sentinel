# Feature Specification: Sentinel AI Patch Recovery

**Feature Branch**: `003-i-need-to`  
**Created**: October 7, 2025  
**Status**: Draft  
**Input**: User description: "I need to build an entirely new version of this application which will build on the existing functionality and will create additional functionality. This additional functionality will have to be using AI in order to deal with complicated cases. So the idea is when our Sentinel workflow runs and it fails because of for example patch application fails during composer operations such as composer require or composer update commands or any other commands it should then gracefully pass to an AI assistant it should not fail and exit with an error but instead it should fail and pass to an AI assistant and AI assistant would need a prompt so we need to also develop this prompt what it should do and what it should not do and the only purpose of that AI assistant would be to investigate the patch application failure access internet investigate if the more recent version of the patch is available if it is available then it needs to apply or change the patch URL in composer.json file And then retry. Again, if it doesnt fail, doesnt work on the retry, we still have to continue our investigation and maintain a log of issues. All logs should be maintained inside the GitHub actions build itself. And our assistant should access, should be able to access this log. so effectively you should try to find if maybe the patch was already merged and it should not make assumptions about that but instead visit the patch URL or find this patch online and see the status typically the patches will be from Drupal.org but even if not from Drupal.org it should still follow the same principle. It should respect the major Drupal version or all other major version constraints and avoid upgrading to major versions or at least behave within the configuration settings that are currently applicable. For now Im planning to support OpenAI models and our AI workflow should only kick in if OpenAI API key was provided in the target project. If it wasnt provided, then the job should fail and provide a report as usual. Our AI agent should also provide enough information in the GitHub Action Summary page to advise that first of all can confirm that AI agent was used and then what it was what it discovered and what fixes it applied and why provides efficient links that it checked and provides efficient evidence in the human readable format."

## Execution Flow (main)
1. Detect Sentinel workflow failures caused by Composer patch operations and capture full diagnostics from the existing logs.
2. Confirm an OpenAI API key is available before invoking any AI activity; otherwise exit with the current failure reporting behaviour.
3. Initiate an "AI Patch Investigation" session that prepares the assistant prompt, passes failure context, and references the live investigation log within the GitHub Actions run.
4. Allow the assistant to research patch status online, compare findings against project version constraints, and recommend updated patch references when appropriate.
5. Apply validated patch updates (when recommended) and re-run the Composer operation once per investigation, capturing outcomes in the shared log.
6. Conclude the workflow by updating the GitHub Action Summary with whether AI support was used, the investigative findings, attempted remedies, external references, and any remaining manual follow-up required.

## ⚡ Quick Guidelines
- Maintain compatibility with Sentinel's security-focused mandate; the AI path must not introduce upgrades beyond configured major-version policies.
- Treat the AI assistant as advisory with auditable outputs—every automated change or retry must be traceable in run logs and the summary report.
- Prefer minimal retries to prevent infinite loops; surface clear guidance for human follow-up when automated remediation cannot resolve the failure.
- Document the change in `CHANGELOG.md` once implemented, linking the new capability to the relevant release version.
- Keep regression coverage expectations explicit so release reviewers can re-run `pytest .tests/unit`, `pytest .tests/integration`, `bats .tests/contract`, and `bash .tests/perf/test_large_lockfile.sh` when behaviour changes.

## Clarifications
### Session 2025-10-07
- Q: When the AI confirms that a patch has already been merged upstream, how should Sentinel behave in that run? → A: Remove the patch automatically unless doing so requires a major-version change (e.g., forcing a dev constraint).
- Q: Beyond the major-version guardrail, which restriction should the AI prompt enforce on automated edits? → A: Allow any Composer adjustments needed provided every change is logged and explained in the action summary.
- Q: What level of detail must each entry in the AI investigation log include? → A: Capture timestamp, action outcome summary, external sources consulted, and any file adjustments proposed or applied.
- Q: If the OpenAI API returns rate-limit or network errors during the investigation, how should Sentinel respond? → A: Retry twice with exponential backoff, then fall back to human follow-up if still failing.

## User Scenarios & Testing *(mandatory)*

### Primary User Story
When Sentinel encounters a Composer patch failure, the release engineer wants the workflow to transition into an AI-guided recovery attempt that researches updated patches, retries the operation safely, and reports back with evidence so they can trust the outcome or know exactly what to do next.

### Acceptance Scenarios
1. **Given** a Composer patch application failure during Sentinel, **When** an OpenAI API key is configured for the target project, **Then** the workflow must launch an AI investigation that logs its steps, attempts a single automated retry with any validated patch update, and publishes a human-readable summary including links consulted.
2. **Given** the same failure but no OpenAI API key supplied, **When** the workflow reaches the AI hand-off step, **Then** it must exit with the standard failure artefacts while advising the user that AI remediation was skipped due to missing credentials.

### Edge Cases
- What happens when the AI assistant determines the referenced patch has already been merged upstream and no replacement is available? The workflow must remove the patch entry and rerun Composer once unless that removal would force a major-version change (e.g., replacing a stable release with `dev`), in which case it documents the finding and instructs the maintainer to intervene manually.
- How does the system handle network timeouts, OpenAI API limits, or inaccessible patch sources? The investigation must note the interruption, halt additional retries, and prompt human review without masking the original error.
- What is the expected behaviour when a recommended patch update would breach the project's major-version constraints? The assistant must flag the conflict, decline to apply the change, and document the reasoning in the action summary.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: Sentinel MUST detect Composer patch-related failures (e.g., `composer require`, `composer update`, or patch application) and initiate an AI investigation only when an OpenAI API key is present.
- **FR-002**: The workflow MUST maintain a dedicated AI investigation log within the GitHub Actions run so both the assistant and human reviewers can reference the same chronology, with each entry capturing the timestamp, action outcome summary, external sources consulted, and any file adjustments proposed or applied.
- **FR-003**: The AI assistant MUST receive a structured prompt that explicitly permits any Composer file adjustment required for remediation, while mandating comprehensive logging and action-summary explanations for each change and preserving major-version guardrails.
- **FR-004**: The investigation MUST gather authoritative information about the failing patch (e.g., visit the patch URL, check upstream status, search for updated revisions) and cite the sources consulted in its findings.
- **FR-005**: When a newer compatible patch is located, the assistant MUST propose the updated reference, ensure it respects project configuration, and trigger a single automated retry of the Composer operation with that adjustment.
- **FR-006**: If the retry succeeds, the workflow MUST mark the run as passed, update the summary with the remediation steps, and ensure the AI log demonstrates what changed.
- **FR-007**: If the retry fails or no safe remediation exists, the workflow MUST conclude with a detailed failure report that includes the AI findings, remaining blockers, and guidance on manual next steps.
- **FR-008**: The Action Summary MUST explicitly state whether the AI path was executed, list the facts discovered, include relevant links, and highlight any repository changes performed during the run.
- **FR-009**: Sentinel MUST retain its existing behaviour when no API key is available, while advising maintainers how to supply credentials for future runs.
- **FR-010**: Implementation MUST add a new topmost `CHANGELOG.md` entry, incrementing the semantic version by one patch from the current head unless release management specifies a higher bump, and document this AI-assisted recovery capability there.
- **FR-011**: The regression plan MUST call for re-running the standard Sentinel test suites (`pytest .tests/unit`, `pytest .tests/integration`, `bats .tests/contract`, `bash .tests/perf/test_large_lockfile.sh`) whenever the AI workflow or retry logic changes.
- **FR-012**: Sentinel MUST retry AI investigations up to two times with exponential backoff when OpenAI returns rate-limit or network errors; after persistent failure it MUST surface the interruption and defer to manual follow-up.
- **FR-012**: When the investigation confirms a patch has already merged upstream, Sentinel MUST remove the patch entry and retry once provided doing so does not require a major-version change; otherwise it MUST preserve the patch and surface manual follow-up guidance.

### Key Entities
- **AI Patch Investigation Session**: Represents a single AI-assisted recovery attempt, capturing the original failure context, prompt configuration, actions taken, and final status.
- **Patch Evidence Log**: Stores references, timestamps, and summaries of external sources reviewed during the session, remaining accessible within the GitHub Actions logs.
- **Action Summary Report**: Human-facing digest presented in the GitHub Action Summary tab, confirming AI usage, remediation outcomes, links consulted, and required follow-up.

## Review & Acceptance Checklist
*GATE: Automated checks run during main() execution*

### Content Quality
- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

### Requirement Completeness
- [ ] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous  
- [x] Success criteria are measurable
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Execution Status
*Updated by main() during processing*

- [x] User description parsed
- [x] Key concepts extracted
- [x] Ambiguities marked
- [x] User scenarios defined
- [x] Requirements generated
- [x] Entities identified
- [ ] Review checklist passed
