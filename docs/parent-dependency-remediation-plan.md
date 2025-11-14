# Parent-Dependency Remediation Plan (Transitive Vulnerability Resolution)

## Problem Statement
- Composer Sentinel currently targets the exact package names returned by `composer audit` for remediation. For ecosystems that ship via meta-packages (e.g., `drupal/core-recommended` pinning `drupal/core` + Symfony), updating the audited package directly may be ineffective or blocked by constraints.
- Example: qld-bsc depends on `drupal/core-recommended` (top-level). `composer audit` reports advisories for `drupal/core`. Running `composer update drupal/core` does not change the lock because `drupal/core-recommended 10.5.1` requires `drupal/core 10.5.1`. The correct target is `drupal/core-recommended` (and core), not `drupal/core` alone.
- Another class: advisories for transitive packages (not in root `require`). We should identify the nearest root-level parent(s) and upgrade those, instead of attempting to upgrade the transitive package directly.

## Goals
- Automatically map an audited package to the most effective update target:
  - If it is a direct root dependency: update that package.
  - If it is transitive: identify the nearest root-level parent and update that instead.
  - Add explicit heuristics for well-known meta-package relationships (Drupal core).
- Preserve existing policy gates (e.g., `mode.max_bump`) and current remediation flow (batch update first, `composer require` fallback when pinned).
- Improve resolution rate without widening scope beyond security-only updates.

## Non-Goals
- Broad, non-security updates unrelated to advisories.
- Replacing Composer’s solver with bespoke constraint logic.
- Introducing new policy keys unless required; the feature should work with current policies by default.

## High-Level Design
1. Build dependency context from the project:
   - Parse `composer.json` to determine root-level requires and require-dev.
   - Parse `composer.lock` to build a reverse dependency graph: for each installed package, track which package(s) require it; also identify which installed packages are root-level.

2. Derive remediation targets per advisory:
   - For each audited package `pkg`:
     - If `pkg` is in root requires/require-dev → target = `pkg`.
     - Else, find the nearest ancestor in the reverse graph that is a root-level package; target = that parent.
     - If none resolved, keep `pkg` as target (conservative fallback).
   - Apply ecosystem heuristics before finalizing:
     - Drupal rule: if audited package starts with `drupal/` and root has `drupal/core-recommended`, map `drupal/core` → `drupal/core-recommended` and ensure both core-recommended and core are included in the update set.
     - Additional meta-packages in future can live in a small heuristic map (see “Extensibility”).

3. Execute remediation:
   - Batch phase: `composer update --with-all-dependencies` on the deduplicated set of chosen targets (grouped by parent to reduce solver conflicts).
   - Re-audit. If advisories remain for a package whose parent target was chosen:
     - Attempt `composer require <parent>:<target-version>` respecting `mode.max_bump` and existing constraints; compute `<target-version>` by scanning available versions (`composer show <parent> --all`) and selecting the highest allowed within the bump policy that also clears the advisory (when minimum fixed is known).
   - Re-audit to confirm.

4. Policy adherence and outcomes:
   - Respect `mode.max_bump` (patch/minor/major). If the fix requires a larger bump than allowed (e.g., `league/commonmark` 1.x → 2.7), mark as `skipped` with reason `policy-max-bump`.
   - If solver/pins block the upgrade, record `skipped` with `pinned-version` and capture the constraint.
   - Maintain existing “unknown severity” escalation flow.

## Algorithm Details
### A. Build reverse dependency graph
- Input: `composer.lock`.
- For each object in `packages` and `packages-dev`:
  - Record `name` and its `require` keys (names only).
  - For each `require` child, add an edge child → parent.
- Identify root-level parents as the set of names that appear in `composer.json` `require` and `require-dev`.

### B. Choose update targets
- For each audited `pkg`:
  - If `pkg ∈ root_requires ∪ root_dev_requires`: target = `pkg`.
  - Else, BFS/DFS up the reverse graph until a root-level parent is found; choose the closest one. If multiple at same distance, choose deterministically (lexical) to keep branch naming stable.
  - Apply heuristics:
    - Drupal core: if `pkg` == `drupal/core` and `drupal/core-recommended` is a root dep, set targets = [`drupal/core-recommended`, `drupal/core`].
  - Add to a `target_set` (dedupe).

### C. Select target versions on `composer require`
- For a require fallback (when the batch update did not change versions):
  - Query available versions of the chosen parent with `composer show --all --format=json`.
  - Compute target within `mode.max_bump` relative to current installed version; select the highest version in-scope.
  - If a minimum fixed version is known from the parsed advisory (e.g., `patchedVersions`/`affectedVersions`), ensure the picked version is >= minimal fixed; otherwise leave result to solver and re-audit to confirm.

### D. Execution strategy & retries
- Try batched targets first to minimize solver churn.
- If batch fails, fall back to per-target sequential updates.
- After every change, re-audit and compute `resolved`, `skipped`, `unknown` as today.

## Code Touchpoints (Main Branch)
- File: `entrypoint.sh` (Python sections)
  - Before current update list is built (today uses `packages = sorted(vulnerabilities.keys())`):
    - Add: `build_revdep_graph(lock_path)` and `choose_update_targets(vulnerabilities, composer_json, revdep)`.
    - Replace usage of `vulnerabilities.keys()` with the computed `target_set` (after heuristics).
  - In `attempt_require_adjustment(...)`:
    - Resolve the parent target again (same helper) and, for Drupal, prefer requiring `drupal/core-recommended` when `drupal/core` is the audited package and `core-recommended` exists at root.
  - Keep existing policy logic for `max_bump` and skipped reasons.

## Extensibility
- Introduce a small vendor heuristic table (in-code) to map audited → parent targets:
  - `{"drupal/core": ["drupal/core-recommended", "drupal/core"]}`
  - Future entries can be added as real-world patterns emerge (e.g., meta-packages of type `metapackage`).
- Optional (later): surface a policy allowlist for “parent mappings” to let consumers override or add project-specific rules without code changes.

## Edge Cases
- Multiple parents: choose the nearest root; if ties, pick lexicographically for stable PR titles/branches.
- No parent found (package is transitive of transitive with no root match due to plugin constraints): fall back to original audited package.
- `mode.include_dev`: when true, consider `require-dev` roots as valid parents; otherwise ignore them.
- Durable PR metadata: use parent targets for PR title entries to reflect actual upgraded packages.

## Acceptance Criteria
1. Drupal scenario (like qld-bsc):
   - Input: root requires `drupal/core-recommended 10.5.1`; audit reports `drupal/core` advisories requiring ≥10.5.6; also `symfony/http-foundation` advisory ≥6.4.29.
   - Expected: Sentinel chooses targets [`drupal/core-recommended`, `drupal/core`, `symfony/http-foundation`], upgrades to core/core-recommended 10.5.6 and symfony 6.4.29; audit clears Drupal and Symfony advisories.
2. Transitive-only vulnerability:
   - If `pkg` is not a root dependency but parent `P` is, Sentinel targets `P`; audit clears when solver permits within policy.
3. Policy bound major bump (e.g., `league/commonmark` 1.x → 2.7.x with `max_bump: patch`):
   - Expected: marked `skipped` with reason `policy-max-bump`; summary reflects unresolved advisory with clear justification.
4. Fallback stability:
   - If batch update fails, sequential per-target attempts still perform partial remediation without regressing current behavior.

## Implementation Steps
1. Implement helpers in the Python block inside `entrypoint.sh`:
   - `load_root_requires(composer_json_path) -> (set, set)`
   - `build_revdep_graph(composer_lock_path) -> dict[child] = set(parents)`
   - `find_nearest_root_parent(pkg, revdep, root_set) -> Optional[str]`
   - `map_to_parent_targets(pkg, roots, revdep) -> list[str]` (includes Drupal heuristic)
2. Replace current package list assembly with `target_set = ⋃ map_to_parent_targets(...)`.
3. Update `attempt_require_adjustment()` to use parent targets, respecting policy `max_bump`.
4. Add small unit tests under `tests/python/` with fixtures for:
   - Drupal core-recommended mapping
   - Transitive-only vulnerability parent selection
   - Policy-bound major upgrade skip
5. Update PR title generation to prefer parent target names for clarity.

## Rollout & Safety
- Ship behind an environment toggle `SENTINEL_PARENT_REMEDIATION` with default `auto` (enabled); allow `off` to revert to legacy behavior quickly if a project reports issues.
- No policy file change required; honors existing `mode.max_bump` and filters.

