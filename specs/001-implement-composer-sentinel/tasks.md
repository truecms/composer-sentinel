# Tasks: Composer Sentinel Security Automation

**Input**: Plan, research, data model, contracts, quickstart located in `/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/`
**Prerequisites**: plan.md, research.md, data-model.md, contracts/, quickstart.md

## Execution Flow (main)
1. Load plan.md and supporting docs to confirm scope and constitutional gates.
2. Enforce security-only policy: flag any request outside Composer advisories or abandoned packages.
3. Generate dependency-ordered tasks (tests before implementation, single durable PR flow, schema alignment, observability). 
4. Validate that each task references exact file paths and can execute independently. 
5. Provide parallel execution guidance for `[P]` tasks touching disjoint files.
6. Output numbered tasks (T###) below.

## Tasks
- [X] **T001** Configure Docker base image and install required tooling in `Dockerfile` (Composer ≥ 2.8.0, git, jq 1.6, yq 4.x, Python 3.11) to satisfy setup prerequisites.
- [X] **T002** Define GitHub Action metadata for the sentinel entrypoint in `actions/sentinel/action.yml`, ensuring it builds the Docker image and passes `sentinel` to `entrypoint.sh`.
- [X] **T003** Define GitHub Action metadata for the automerge entrypoint in `actions/automerge/action.yml`, wiring inputs and secrets for merge execution.
- [X] **T004** Implement command dispatcher in `entrypoint.sh` that routes `sentinel` and `automerge` arguments to dedicated scripts with strict error handling.
- [X] **T005 [P]** Author failing contract test `/.tests/contract/test_sentinel_run_contract.bats` that validates `/runs/sentinel` OpenAPI schema responses and ensures security-only operations.
- [X] **T006 [P]** Author failing contract test `/.tests/contract/test_automerge_action.bats` covering `/runs/automerge` responses for merged, skipped, and blocked outcomes.
- [X] **T007 [P]** Author failing contract test `/.tests/contract/test_unknown_severity_issue.py` that verifies issue metadata, labels, and append-only body format.
- [X] **T008 [P]** Create integration test `/.tests/integration/test_durable_pr_flow.py` simulating a vulnerable repo to assert durable PR updates, rebase-from-production, and structured PR body tables.
- [X] **T009 [P]** Create integration test `/.tests/integration/test_unknown_severity_escalation.py` validating consolidated issue creation/update without failing the workflow.
- [X] **T010 [P]** Create integration test `/.tests/integration/test_policy_exclusion_documentation.py` ensuring skipped advisories are justified per `.github/composer-sentinel-settings.yml` (and legacy `.github/composer-sentinel.yml`).
- [X] **T011 [P]** Create integration test `/.tests/integration/test_renovate_guard.py` asserting warn/block behaviour when Renovate signals are detected.
- [X] **T012** Implement sentinel run orchestration in `src/sentinel.sh` (arg parsing, composer audit invocation, durable PR setup) to satisfy contract and integration tests.
- [X] **T013** Add composer audit parsing, policy enforcement, and rollback safeguards in `src/sentinel.sh`, ensuring security-only updates and zero-exit warnings.
- [X] **T014** Implement production branch rebase/sync logic in `src/sentinel.sh` prior to lockfile writes, logging conflicts with actionable guidance.
- [X] **T015** Render structured run summaries and advisory tables in `src/render_pr.py`, appending context without overwriting history.
- [X] **T016** Manage consolidated unknown-severity issue lifecycle in `src/null_severity_issue.sh` (create/update/close per policy), including GitHub API interactions.
- [X] **T017** Implement policy validation CLI in `src/validate_policy.py` and update `schemas/policy.schema.json` to enforce strict configuration.
- [X] **T018** Implement Renovate guard detection and messaging in `src/renovate_guard.sh`, integrating with sentinel flow to warn or exit cleanly.
- [X] **T019** Implement auto-merge workflow logic in `src/automerge.sh`, honouring required checks and merge policies.
- [X] **T020** Implement self-update capability in `src/self_update.py` to update consumer workflows while respecting major pinning.
- [X] **T021** Update `templates/pr_body.md.tmpl` to include structured sections for resolved, skipped, and unknown advisories with append-only behaviour.
- [X] **T022** Ensure GitHub client utilities in `src/render_pr.py`/`src/null_severity_issue.sh` handle pagination, retries, and rate limits per observability requirements.
- [X] **T023 [P]** Add unit tests for logging and GitHub annotation formatting in `/.tests/unit/test_logging.py`.
- [X] **T024 [P]** Add unit tests for policy validation edge cases in `/.tests/unit/test_policy_validator.py`.
- [X] **T025** Add performance regression script `/.tests/perf/test_large_lockfile.sh` simulating large composer.lock updates to ensure run completes within 10 minutes.
- [X] **T026 [P]** Update `docs/composer-sentinel-spec-v3.md` and `/Users/ivan/websites/sites/composer-sentinel/specs/001-implement-composer-sentinel/quickstart.md` with any behavioural deltas discovered during implementation.
- [X] **T027** Add GitHub Actions workflow `.github/workflows/tests.yml` installing bats and running contract/integration/unit test suites on push and PR.
- [X] **T028** Final verification task: run full Sentinel + Automerge workflows in a dry-run environment, confirm integration tests pass, and document outcomes in the durable PR description.
- [X] **T029** Detect PHP version constraints from `composer.json`/`composer.lock` and align the Sentinel runtime before executing Composer commands.
- [X] **T030** Update the Docker build to install the PHP version resolved from the policy runtime configuration (`runtime.php.version`), falling back to Composer metadata (`config.platform.php` or `require.php`) only when the policy omits it, ensuring all Composer operations within a run execute under the same PHP minor version.
- [X] **T031** Remove reliance on the action input defaulting `production-branch` to `main`, ensuring Sentinel suppresses the override notice when policy already provides the base branch and updating action metadata/documentation accordingly.
- [X] **T032 [P]** Author failing integration test `/.tests/integration/test_dependency_release_notes_table.py` that asserts the durable PR body contains a dependency update table listing package, from → to versions, advisory IDs, and release notes links for each resolved advisory.
- [X] **T033** Extend `src/sentinel.sh` to capture per-package version deltas and advisory metadata in the run artifact consumed by `render_pr.py`, including Packagist URLs needed for release notes resolution.
- [X] **T034** Implement release notes enrichment utility in `src/release_notes.py` (or equivalent module) with unit coverage under `/.tests/unit/test_release_notes.py`, resolving changelog or GitHub release URLs from Packagist metadata and providing summary highlights.
- [X] **T035** Update `src/render_pr.py` and `templates/pr_body.md.tmpl` to render the dependency update detail table with release notes links and highlights, ensuring append-only behaviour and backwards-compatible formatting for historic sections.
- [X] **T036** Extend Sentinel and Automerge workflows to honour a policy-driven Git author (`git.actor.username/email/token_secret`), wire credentials into pushes/PR creation, update schema, templates, and README with setup guidance, and verify downstream workflows trigger when using the configured token.
- [X] **T037 [P]** Author failing integration test `/.tests/integration/test_durable_pr_title.py` asserting the durable PR title uses the `sec:` prefix and enumerates each updated package with its target version.
- [X] **T038** Extend `src/sentinel.sh` (or associated GitHub client helper) to compose and set the durable PR title according to the `sec:` convention, preserving existing title when no updates occur.
- [X] **T039** Document the PR title convention in `templates/pr_body.md.tmpl` comments and update any operator messaging (`src/render_pr.py`) to warn when the title diverges from the expected `sec:` format.
- [X] **T040 [P]** Add contract/integration coverage ensuring `merge_policy.force` still requires required status checks to succeed before automerge proceeds.
- [X] **T041** Update `src/automerge.sh` and related helpers to raise/update a GitHub issue when merge conflicts prevent sentinel from completing, even in force mode; include unit coverage.
- [X] **T042** Extend documentation (README, quickstart, policy spec) with guidance on force merges, conflict escalation, and check requirements once implementation lands.
- [X] **T040 [P]** Author failing integration test `/.tests/integration/test_registry_auth.py` ensuring Sentinel logs into the configured Docker registry using environment variables and falls back to warnings when credentials are absent.
- [X] **T041** Implement registry authentication helper (e.g., `src/docker_auth.sh`) that reads `SENTINEL_DOCKER_REGISTRY`, `SENTINEL_DOCKER_USERNAME`, and `SENTINEL_DOCKER_PASSWORD`/`SENTINEL_DOCKER_TOKEN`, performing `docker login` before image pulls and sanitising logs.
- [X] **T042** Wire registry authentication into `entrypoint.sh`/workflow invocation paths so both Source and Target repositories attempt login prior to pulling the Sentinel image, emitting structured warnings on failure.
- [X] **T043** Update documentation (`README.md`, `specs/001-implement-composer-sentinel/quickstart.md`, workflow examples) with Source/Target terminology and Docker registry configuration instructions emphasising GitHub secrets over policy files.
- [X] **T044 [P]** Extend policy/unit tests (`/.tests/unit/test_policy_validator.py`) and fixtures to require `runtime.php.version` in `.github/composer-sentinel-settings.yml`, covering invalid/missing values and ensuring schema alignment.
- [X] **T045 [P]** Add integration test `/.tests/integration/test_runtime_php_version.py` that supplies a policy YAML with `runtime.php.version` (e.g., 8.3) and asserts all Sentinel composer invocations run under that PHP minor version regardless of composer.json contents.
- [X] **T046** Update `schemas/policy.schema.json`, `validate_policy.py`, and related documentation to include the `runtime.php` block (version, optional extensions), marking `runtime.php.version` as required and documenting fallback behaviour when omitted.
- [X] **T047** Refactor `src/sentinel.sh` (and helpers) to consume `runtime.php.version`, install/switch to the requested PHP interpreter before any composer commands, and remove reliance on composer.json/composer.lock detection except as a fallback when policy does not specify a version.
- [X] **T048 [P]** Author failing integration test `/.tests/integration/test_existing_durable_pr_skip.py` that seeds a durable branch + open PR and asserts Sentinel exits early with `skipped-existing-pr` status and no push attempts.
- [X] **T049** Implement durable branch/PR detection in `src/sentinel.sh`, short-circuiting before composer operations, logging the skip reason, and returning the new status.
- [X] **T050** Update documentation and logging surfaces (`README.md`, quickstart, templates/pr_body.md.tmpl notices) to describe the durable PR skip behaviour and ensure operators know the workflow will not reprocess until the PR is merged.
- [X] **T051** Align automerge target detection so `src/automerge.sh` relies on `pr.base` for both durable branch creation and merge targets, remove `merge_policy.target_branch` support from schema/runtime, and add regression coverage preventing divergent targets.
- [X] **T052** Extend the policy schema, validator, and documentation to introduce a required `production.branch` (with optional `workflow_sync`) distinct from `pr.base`, including fixtures exercising both matching and divergent configurations.
- [X] **T053** Update `entrypoint.sh`, `src/sentinel.sh`, and related helpers to source the production branch from the new policy field, ensure durable PR rebases from `production.branch`, and emit notices when scheduled sync is required.
- [X] **T054 [P]** Add contract/integration coverage validating behaviour when `production.branch` differs from `pr.base`, including enforcement that Sentinel refuses to proceed if the sync workflow flag is true but the workflow file is absent.
- [X] **T055** Provide a templated GitHub Actions workflow (`examples/workflows/composer-sentinel-sync.yml`, to be copied as `.github/workflows/composer-sentinel-sync.yml` in consumer repos; the legacy `.github/workflows/sentinel-sync.yml` name remains supported) that fast-forwards `pr.base` from `production.branch`, wire it into repository templates, and document scheduling/setup guidance.

### PR Title/Body Wiring Addenda
- [X] **T056** Wire `src/sentinel.sh` to invoke `src/render_pr.py update-pr` after each run, appending Dependency Updates (From → To) and other sections to the durable PR body using the generated run payload.

- [X] **T057** Normalize durable PR titles in `src/render_pr.py update-pr`: compute from dependency updates (`build_sec_title`) and set via the Issues API when the current title is empty, generic, or missing the `sec:` prefix; otherwise warn without overwrite.

- [X] **T058** Replace the fallback PR creation title in `entrypoint.sh`’s `ensure_pr()` with the computed `sec:` title when available; retain generic only as a last resort.
- [X] **T059** Extend advisory parsing in `src/composer_audit.py` to surface CVE identifiers, advisory URLs, reported timestamps, and derive Drupal-specific severity labels from advisory titles when `severity` is null, ensuring these fields propagate through the `composer_audit` payload.
- [X] **T060** Update GitHub summary rendering in `src/sentinel.sh` to add a CVE column, hyperlink advisories to their source URLs, include reported-at metadata, and introduce explicit tables enumerating skipped advisories (with policy reason) and manual-review items (unknown severity) with clickable CVE/PSA links.
- [X] **T061** Update PR body generation (`src/render_pr.py`, `templates/pr_body.md.tmpl`) so the durable PR history mirrors the GitHub summary, including the new CVE and reported columns, Drupal severity annotations, advisory hyperlinks, and dedicated tables for skipped and manual-review advisories.
- [X] **T062** Refresh supporting docs (`specs/001-implement-composer-sentinel/spec.md`, `specs/001-implement-composer-sentinel/data-model.md`, `docs/composer-sentinel-spec-v3.md`, and template inline comments) to capture the enriched advisory metadata requirements, uniform summary/PR columns, and Drupal risk-level parsing expectations.
- [X] **T063** Add/update automated coverage (e.g., `/.tests/integration/test_durable_pr_flow.py`, `/.tests/integration/test_policy_exclusion_documentation.py`, `/.tests/integration/test_unknown_severity_escalation.py`) validating advisory metadata propagation, Drupal severity extraction, and rendering of the enhanced summary/PR tables including skipped and manual-review entries.
- [X] **T064** Collapse duplicate advisory tables into a single remediation table with merged version column, update `src/sentinel.sh` and `src/render_pr.py` to emit policy/manual review sections as narratives, and align specifications/documentation.

## Dependencies
- Tests (T005–T011) MUST exist and fail before corresponding implementation tasks (T012–T022).
- T012 → T013 → T014 share `src/sentinel.sh` and must execute sequentially.
- T015 depends on T012–T014 outputs before rendering summaries.
- T016 depends on T012, T015 for issue context.
- T017 must precede template updates (T021) and downstream tasks using schema validation.
- T018 depends on T012; T019 depends on durable PR readiness (T012–T015).
- T020 depends on policy validation (T017) and durable PR flow (T012).
- T022 requires preceding GitHub interactions from T015–T019.
- T029 must complete before adjusting Docker packaging in T030.
- T032 depends on durable PR integration scaffolding from T008 and renderer scaffolding from T015.
- T033 depends on sentinel core orchestration (T012–T014) and advisory parsing (T013).
- T034 depends on policy validation outputs (T017) and new metadata emitted in T033.
- T035 depends on renderer groundwork (T015), enrichment utilities (T034), and template availability (T021).
- T036 depends on durable PR orchestration (T012–T015) and policy/schema updates (T017), and must land before documenting or enforcing workflow behaviour in README/quickstart.
- T037 depends on durable PR integration scaffolding from T008, renderer scaffolding from T015, and policy documentation from T021.
- T038 depends on sentinel core orchestration (T012–T014) and GitHub client utilities (T022).
- T039 depends on template updates (T021), renderer enhancements (T035), and title setting logic (T038).
- T040 depends on automerge wiring (T036) and should run before implementing conflict handling (T041).
- T041 depends on T012–T015 and T036, and should follow the new tests from T040.
- T042 depends on T036, T040, and T041 to ensure docs reflect actual behaviour.
- T040 depends on integration scaffolding from T008 and Docker tooling from T001.
- T041 depends on registry tests from T040 and sentinel orchestration (T012–T014).
- T042 depends on registry helper (T041) and GitHub workflow integrations (T022).
- T043 depends on implementation work (T041–T042) and documentation baselines (README.md, quickstart).
- T044 depends on policy validation groundwork (T017) and must complete before runtime PHP implementation tasks.
- T045 depends on integration scaffolding from T008/T015 and the schema update in T046.
- T046 depends on policy validation tooling (T017) and precedes runtime runtime implementation (T047) and Docker packaging changes (T030).
- T047 depends on runtime schema updates (T046), Docker packaging work (T030), and existing composer execution flow (T012–T014).
- T048 depends on durable PR integration scaffolding from T008 and branch prefix documentation from T021.
- T049 depends on detection tests from T048 and sentinel orchestration (T012–T014).
- T050 depends on implementation work (T049) and documentation baselines updated in T043.
- Polish tasks (T023–T028) run after core implementation.

## Parallel Execution Example
```
/specify run --task T005
/specify run --task T006
/specify run --task T007
/specify run --task T008
```
These `[P]` tasks touch distinct test files and can run concurrently before implementation begins.
