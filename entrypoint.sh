#!/usr/bin/env bash
set -euo pipefail

SCRIPT_SOURCE="${BASH_SOURCE[0]}"
if [[ "${SCRIPT_SOURCE}" == */* ]]; then
  SCRIPT_DIR_PART="${SCRIPT_SOURCE%/*}"
  [[ -z "${SCRIPT_DIR_PART}" ]] && SCRIPT_DIR_PART="."
  SCRIPT_DIR="$(cd "${SCRIPT_DIR_PART}" && pwd)"
else
  SCRIPT_DIR="$(pwd)"
fi
HOST_SRC_DIR="${SCRIPT_DIR}/src"
CONTAINER_SRC_DIR="/workspace/src"
if [[ -d "${CONTAINER_SRC_DIR}" ]]; then
  COMPOSER_SENTINEL_ROOT="$( cd "${CONTAINER_SRC_DIR}/.." && pwd )"
  export COMPOSER_SENTINEL_ROOT
else
  export COMPOSER_SENTINEL_ROOT="${SCRIPT_DIR}"
fi

if [[ -n "${GITHUB_WORKSPACE:-}" ]]; then
  git config --global --add safe.directory "${GITHUB_WORKSPACE}" >/dev/null 2>&1 || true
fi

resolve_script() {
  local name="$1"
  local host_path="${HOST_SRC_DIR}/${name}.sh"
  local container_path="${CONTAINER_SRC_DIR}/${name}.sh"

  if [[ -x "${container_path}" ]]; then
    echo "${container_path}"
    return
  fi

  if [[ -x "${host_path}" ]]; then
    echo "${host_path}"
    return
  fi

  echo "::error::Unable to locate ${name}.sh in ${container_path} or ${host_path}" >&2
  exit 70
}

has_flag() {
  local flag="$1"
  shift || true
  while [[ $# -gt 0 ]]; do
    if [[ "$1" == "${flag}" ]]; then
      return 0
    fi
    shift
  done
  return 1
}

create_temp_dir() {
  local prefix="${1:-/tmp/sentinel-runner}"

  if command -v mktemp >/dev/null 2>&1; then
    mktemp -d "${prefix}-XXXXXX" 2>/dev/null && return 0
  fi

  if command -v python3 >/dev/null 2>&1; then
    local python_dir
    python_dir="$(python3 - "${prefix}" <<'PY'
import os
import sys
import tempfile

prefix = sys.argv[1]
base_dir, base_prefix = os.path.split(prefix)
if not base_dir:
    base_dir = None
else:
    os.makedirs(base_dir, exist_ok=True)

path = tempfile.mkdtemp(prefix=(base_prefix or "sentinel") + "-", dir=base_dir)
print(path, end="")
PY
)"
    if [[ $? -eq 0 && -n "${python_dir}" ]]; then
      printf '%s\n' "${python_dir}"
      return 0
    fi
  fi

  return 1
}

setup_ai_environment() {
  # Ensure RUNNER_TEMP exists so the AI helper can persist investigation logs.
  local runner_dir="${RUNNER_TEMP:-}"
  if [[ -n "${runner_dir}" ]]; then
    if [[ ! -d "${runner_dir}" ]]; then
      if ! mkdir -p "${runner_dir}" 2>/dev/null; then
        runner_dir=""
      fi
    fi
  fi

  if [[ -z "${runner_dir}" ]]; then
    if runner_dir="$(create_temp_dir "/tmp/sentinel-runner")"; then
      export RUNNER_TEMP="${runner_dir}"
    else
      runner_dir="${TMPDIR:-/tmp}/sentinel-runner"
      mkdir -p "${runner_dir}" 2>/dev/null || runner_dir="/tmp"
      export RUNNER_TEMP="${runner_dir}"
    fi
  else
    export RUNNER_TEMP="${runner_dir}"
  fi

  local log_path="${RUNNER_TEMP%/}/sentinel-ai-log.jsonl"
  export SENTINEL_AI_LOG_PATH="${log_path}"

  # Guarantee the GitHub summary destination exists; fall back to RUNNER_TEMP when absent.
  local summary_path="${GITHUB_STEP_SUMMARY:-}"
  if [[ -n "${summary_path}" ]]; then
    local summary_dir
    if [[ "${summary_path}" == */* ]]; then
      summary_dir="${summary_path%/*}"
    else
      summary_dir="."
    fi
    if ! mkdir -p "${summary_dir}" 2>/dev/null; then
      summary_path=""
    fi
  fi

  if [[ -z "${summary_path}" ]]; then
    summary_path="${RUNNER_TEMP%/}/github-step-summary.md"
    export GITHUB_STEP_SUMMARY="${summary_path}"
  fi

  # Keep Python imports stable when executed from arbitrary working directories.
  if [[ -d "${COMPOSER_SENTINEL_ROOT}" ]]; then
    case ":${PYTHONPATH:-}:" in
      *:"${COMPOSER_SENTINEL_ROOT}":*) ;;
      *) export PYTHONPATH="${COMPOSER_SENTINEL_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" ;;
    esac
  fi
}

create_sentinel_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Set

ROOT_DIR = Path(os.environ.get("COMPOSER_SENTINEL_ROOT", Path.cwd()))
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))

from sentinel_proc import run_command  # type: ignore

DEFAULT_PRODUCTION_BRANCH = "main"
DEFAULT_BRANCH_PREFIX = "deps/"
DEFAULT_ACTOR_TOKEN_SECRET = "COMPOSER_SENTINEL_TOKEN"
DEFAULT_POLICY_PATH = ".github/composer-sentinel-settings.yml"
LEGACY_POLICY_PATH = ".github/composer-sentinel.yml"
CONFIG_UPGRADE_BRANCH = "sentinel/configuration-updgrade"

from security import (  # type: ignore
    is_allowed_token_env as _is_allowed_token_env,
    validate_repo as _validate_repo,
    composer_env as _composer_env,
    describe_exception as _describe_exception,
    describe_process_failure as _describe_process_failure,
    git_push as _git_push,
    mask_secret as _mask_secret,
)
from render_pr import GitHubClient, GitHubError  # type: ignore
from composer_audit import evaluate_audit
import lock_policy  # type: ignore
import policy as sentinel_policy  # type: ignore
from remediation import select_target_version as remediation_select_target_version  # type: ignore
import verification as sentinel_verification  # type: ignore
from yaml_util import minimal_yaml_load  # type: ignore


def _escape_workflow_cmd(value: str) -> str:
    return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def notice(message: str) -> None:
    print(f"::notice::{_escape_workflow_cmd(message)}", file=sys.stderr, flush=True)


def warning(message: str) -> None:
    print(f"::warning::{_escape_workflow_cmd(message)}", file=sys.stderr, flush=True)


def run(cmd: List[str], *, cwd: Path, check: bool = False, capture_output: bool = False) -> subprocess.CompletedProcess:
    # Composer may run third-party plugin code: never hand it push/API tokens.
    env = _composer_env() if cmd and cmd[0] == "composer" else None
    return run_command(cmd, cwd=str(cwd), check=check, capture_output=capture_output, text=True, env=env)


def load_lock_versions(lock_path: Path) -> Dict[str, str]:
    versions: Dict[str, str] = {}
    if not lock_path.exists():
        warning("composer.lock not found; version mapping unavailable")
        return versions
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        warning(f"Failed to parse composer.lock: {exc}")
        return versions
    # Best-effort mapping for reporting only; malformed lock data is rejected
    # by the audit verification (lock_policy.read_locked_packages).
    sections = [data.get(s) for s in ("packages", "packages-dev")] if isinstance(data, dict) else []
    for entries in sections:
        for pkg in entries if isinstance(entries, list) else []:
            name = pkg.get("name") if isinstance(pkg, dict) else None
            version = pkg.get("version") if isinstance(pkg, dict) else None
            if isinstance(name, str) and name:
                versions[name] = (version if isinstance(version, str) else "").lstrip("v")
    return versions


# --- Foundational helpers: root requires + reverse deps (T004–T006) ---
def load_root_requires(composer_json_path: Path) -> Tuple[Set[str], Set[str]]:
    """Return (require, require-dev) root package name sets.

    - Reads composer.json if present and parses the `require` and `require-dev` maps.
    - Returns empty sets if file is missing or invalid.
    - Only includes dependency names that look like Composer packages (contain '/'),
      ignoring platform packages like `php`, `ext-*`, and `lib-*`.
    """
    req: Set[str] = set()
    req_dev: Set[str] = set()
    if not composer_json_path.exists():
        warning("composer.json not found; root require sets unavailable (T004)")
        return req, req_dev
    try:
        data = json.loads(composer_json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        warning(f"Failed to parse composer.json (T004): {exc}")
        return req, req_dev

    def collect(section: str) -> Set[str]:
        out: Set[str] = set()
        raw = data.get(section)
        if isinstance(raw, dict):
            for name in raw.keys():
                if not isinstance(name, str):
                    continue
                lname = name.strip().lower()
                if not lname:
                    continue
                # Exclude platform packages
                if lname == "php" or lname.startswith("ext-") or lname.startswith("lib-"):
                    continue
                # Heuristic: Composer packages contain a slash
                if "/" in lname:
                    out.add(lname)
        return out

    req = collect("require")
    req_dev = collect("require-dev")
    return req, req_dev


def build_revdep_graph(composer_lock_path: Path) -> Dict[str, Set[str]]:
    """Build a reverse dependency graph from composer.lock (T005).

    Returns a mapping: child_package -> {parent_packages} for packages listed in
    composer.lock `packages` and `packages-dev`. Platform requirements are ignored.
    """
    graph: Dict[str, Set[str]] = {}
    if not composer_lock_path.exists():
        warning("composer.lock not found; reverse dependency graph unavailable (T005)")
        return graph
    try:
        lock = json.loads(composer_lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        warning(f"Failed to parse composer.lock (T005): {exc}")
        return graph

    all_sections = []
    for sec in ("packages", "packages-dev"):
        items = lock.get(sec)
        if isinstance(items, list):
            all_sections.extend([p for p in items if isinstance(p, dict)])

    # Known package names present in lock; used to filter platform requirements
    present: Set[str] = set()
    for pkg in all_sections:
        name = pkg.get("name")
        if isinstance(name, str) and name.strip():
            present.add(name.strip().lower())

    def add_edge(child: str, parent: str) -> None:
        if child not in graph:
            graph[child] = set()
        graph[child].add(parent)

    for pkg in all_sections:
        parent_name_raw = pkg.get("name")
        if not isinstance(parent_name_raw, str) or not parent_name_raw.strip():
            continue
        parent = parent_name_raw.strip().lower()

        for req_field in ("require", "require-dev"):
            reqs = pkg.get(req_field)
            if not isinstance(reqs, dict):
                continue
            for dep_name_raw in reqs.keys():
                if not isinstance(dep_name_raw, str):
                    continue
                dep = dep_name_raw.strip().lower()
                if not dep or dep == "php" or dep.startswith("ext-") or dep.startswith("lib-"):
                    continue
                # Only add edges to packages actually present in lock
                if dep in present:
                    add_edge(dep, parent)

    return graph


def find_nearest_root_parent(
    package: str,
    revdep: Dict[str, Set[str]],
    root_set: Set[str],
) -> Optional[Tuple[str, int]]:
    """Find the nearest root parent for `package` (T006).

    Performs BFS over the reverse dependency graph until a parent in `root_set`
    is found. Returns (root_parent_name, distance). If none found, returns None.
    Names are compared case-insensitively using lower-case keys.
    """
    start = (package or "").strip().lower()
    if not start:
        return None
    if start in root_set:
        return (start, 0)

    visited: Set[str] = {start}
    frontier: List[Tuple[str, int]] = [(start, 0)]
    while frontier:
        node, dist = frontier.pop(0)
        parents = revdep.get(node) or set()
        for p in sorted(parents):  # sorted for determinism
            if p in visited:
                continue
            if p in root_set:
                return (p, dist + 1)
            visited.add(p)
            frontier.append((p, dist + 1))
    return None


def find_nearest_root_parents(
    package: str,
    revdep: Dict[str, Set[str]],
    root_set: Set[str],
) -> List[Tuple[str, int]]:
    """Return all nearest root parents for a package with shared minimum distance.

    Explores reverse dependencies breadth‑first and collects every root package
    encountered at the first distance where a root is found. Results are sorted
    by parent name for determinism.
    """
    start = (package or "").strip().lower()
    if not start:
        return []
    if start in root_set:
        return [(start, 0)]

    visited: Set[str] = {start}
    frontier: List[Tuple[str, int]] = [(start, 0)]
    found: List[Tuple[str, int]] = []
    min_dist: Optional[int] = None
    while frontier:
        node, dist = frontier.pop(0)
        if min_dist is not None and dist > min_dist:
            break
        parents = revdep.get(node) or set()
        for p in sorted(parents):
            if p in visited:
                continue
            if p in root_set:
                found.append((p, dist + 1))
                min_dist = (dist + 1) if min_dist is None else min_dist
            else:
                frontier.append((p, dist + 1))
            visited.add(p)
    found.sort(key=lambda item: item[0])
    return found


def map_to_parent_targets(
    package: str,
    root_set: Set[str],
    revdep: Dict[str, Set[str]],
) -> List[str]:
    """Map a vulnerable package to one or more parent update targets (T007).

    Current heuristic (minimal, deterministic):
    - If the package itself is a root requirement, target the package.
    - Else, pick the nearest root parent via BFS (see T006). If found, target it.
    - Else, fall back to the package itself to avoid global updates while still
      attempting remediation. This keeps the run always-green and explicit.

    Future work (T013) will enrich this with Drupal meta/bundle logic.
    """
    p = (package or "").strip().lower()
    if not p:
        return []
    # T013: Drupal meta-package heuristic. When the project uses
    # drupal/core-recommended at the root and a vulnerability is reported
    # for drupal/core, target both core-recommended and core in that order.
    if p == "drupal/core" and "drupal/core-recommended" in root_set:
        return ["drupal/core-recommended", "drupal/core"]
    if p in root_set:
        return [p]
    nearest = find_nearest_root_parent(p, revdep, root_set)
    if nearest and nearest[0]:
        return [nearest[0]]
    # Fallback: update the vulnerable package explicitly
    return [p]

    # --- Deterministic sorting helpers (T002) ---
def _norm(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.strip().lower()

def sort_resolved_entries(entries: List[Dict[str, Any]]) -> None:
    entries.sort(
        key=lambda e: (
            _norm(e.get("package")),
            _norm(e.get("target_version")),
            _norm(e.get("advisory_id")),
            _norm(e.get("cve")),
        )
    )

def sort_skipped_entries(entries: List[Dict[str, Any]]) -> None:
    entries.sort(
        key=lambda e: (
            _norm(e.get("package")),
            _norm(e.get("reason")),
            _norm(e.get("advisory_id")),
            _norm(e.get("cve")),
        )
    )

def sort_unknown_entries(entries: List[Dict[str, Any]]) -> None:
    entries.sort(
        key=lambda e: (
            _norm(e.get("package")),
            _norm(e.get("advisory_id")),
            _norm(e.get("severity")),
            _norm(e.get("cve")),
        )
    )

def package_advisories(package_entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return every advisory parsed for a package (falls back to the entry)."""
    items = package_entry.get("advisories") if isinstance(package_entry, dict) else None
    if isinstance(items, list) and items:
        return [item for item in items if isinstance(item, dict)]
    return [package_entry] if isinstance(package_entry, dict) else []


def advisory_report_fields(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Common reporting fields for a single advisory."""
    return {
        "advisory_id": entry.get("advisory_id") or "unknown-advisory",
        "cve": entry.get("cve") or "",
        "advisory_url": entry.get("advisory_url") or "",
        "reported_at": entry.get("reported_at") or "",
        "severity": entry.get("severity") or "unknown",
        "drupal_risk": entry.get("drupal_risk") or "",
    }


@dataclass
class Outcome:
    resolved: List[Dict]
    skipped: List[Dict]
    unknown: List[Dict]
    branch: str
    pr_base: str
    pr_title: Optional[str]
    pr_number: Optional[int]
    pr_url: Optional[str]
    pr_status: str
    sync_status: str
    composer_version: Optional[str]
    runtime: Dict[str, Any]
    production_branch: str
    production_workflow_sync: bool
    git_actor: Optional[str]
    git_actor_token_secret: Optional[str]
    git_actor_token_present: bool
    allow_auto_merge: bool
    force_auto_merge: bool
    # Policy-derived request fields (renovate guard, PR settings, abandoned packages, ...)
    extras: Dict[str, Any] = field(default_factory=dict)
    unresolved: List[Dict] = field(default_factory=list)
    parent_mappings: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    # Audit verification of this run (see src/verification.py).
    verification: Dict[str, Any] = field(
        default_factory=lambda: {"status": "skipped", "errors": [], "head_sha": None, "recorded": False}
    )


SENTINEL_COMMIT_SUBJECT = "chore: apply composer security updates"


def fetch_remote_branch(workspace: Path, branch: str) -> Optional[str]:
    """Fetch ``branch`` into ``origin/<branch>`` and return its SHA (None if absent)."""
    listing = run(
        ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"],
        cwd=workspace,
        capture_output=True,
    )
    if listing.returncode != 0 or not listing.stdout.strip():
        return None
    fetched = run(
        ["git", "fetch", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"],
        cwd=workspace,
        capture_output=True,
    )
    if fetched.returncode != 0:
        return None
    sha = run(
        ["git", "rev-parse", f"refs/remotes/origin/{branch}"],
        cwd=workspace,
        capture_output=True,
    ).stdout.strip()
    return sha or None


def ensure_branch(
    workspace: Path,
    branch_name: str,
    base_branch: str,
    production_branch: str,
    repo: str,
    push_token: Optional[str] = None,
    reuse_existing: bool = True,
) -> Tuple[str, str]:
    """Check out the durable branch rebased onto the base branch.

    Returns ``(sync_status, remote_sha)`` where ``remote_sha`` is the SHA the
    remote durable branch pointed at when fetched ("" when it does not exist).
    The SHA is used as the explicit ``--force-with-lease`` expectation.
    When ``reuse_existing`` is False (no open durable PR), a leftover remote
    branch is replaced by a fresh branch cut from the base.
    """
    sync_status = "clean"

    run(
        ["git", "fetch", "origin", f"+refs/heads/{production_branch}:refs/remotes/origin/{production_branch}"],
        cwd=workspace,
        check=True,
    )

    if base_branch != production_branch:
        base_remote = run(
            ["git", "ls-remote", "--heads", "origin", base_branch],
            cwd=workspace,
            capture_output=True,
        )
        base_exists = bool(base_remote.stdout.strip())
        if not base_exists:
            notice(
                f"Base branch '{base_branch}' missing on origin; creating from '{production_branch}'"
            )
            run(
                ["git", "branch", "-f", base_branch, f"origin/{production_branch}"],
                cwd=workspace,
                check=True,
            )
            if not push_token:
                warning(
                    "Cannot create durable PR base branch because no push token is available"
                )
                raise SystemExit(68)
            if not push_branch(workspace, repo, base_branch, push_token, expected_sha="", source=base_branch):
                raise SystemExit(68)
            notice(
                f"Created durable PR base branch '{base_branch}' from '{production_branch}'"
            )
        run(
            ["git", "fetch", "origin", f"+refs/heads/{base_branch}:refs/remotes/origin/{base_branch}"],
            cwd=workspace,
            check=True,
        )
    rebase_target = f"origin/{base_branch}"
    remote_sha = fetch_remote_branch(workspace, branch_name) or ""
    if remote_sha and reuse_existing:
        run(
            ["git", "checkout", "-B", branch_name, f"origin/{branch_name}"],
            cwd=workspace,
            check=True,
        )
        has_merge_base = run(
            ["git", "merge-base", rebase_target, "HEAD"], cwd=workspace, capture_output=True
        ).returncode == 0
        if not has_merge_base:
            shallow = run(
                ["git", "rev-parse", "--is-shallow-repository"], cwd=workspace, capture_output=True
            ).stdout.strip() == "true"
            if shallow:
                run(["git", "fetch", "--unshallow", "origin"], cwd=workspace, capture_output=True)
        # Rebase writes commits, so it needs a committer identity on fresh runners.
        configure_git_identity(workspace)
        rebased = run(["git", "rebase", rebase_target], cwd=workspace, capture_output=True)
        if rebased.returncode != 0:
            warning(
                f"Rebasing durable branch '{branch_name}' onto {rebase_target} failed; "
                "rebuilding it from the base branch"
            )
            run(["git", "rebase", "--abort"], cwd=workspace, capture_output=True)
            run(
                ["git", "checkout", "-B", branch_name, rebase_target],
                cwd=workspace,
                check=True,
            )
            sync_status = "rebuilt"
    else:
        run(
            ["git", "checkout", "-B", branch_name, rebase_target],
            cwd=workspace,
            check=True,
        )
    return sync_status, remote_sha


def configure_git_identity(workspace: Path) -> None:
    run(
        ["git", "config", "user.name", os.environ.get("SENTINEL_GIT_NAME", "Composer Sentinel")],
        cwd=workspace,
        check=True,
    )
    run(
        ["git", "config", "user.email", os.environ.get("SENTINEL_GIT_EMAIL", "security-bot@truecms.invalid")],
        cwd=workspace,
        check=True,
    )


def push_branch(
    workspace: Path,
    repo: str,
    branch: str,
    token: str,
    expected_sha: Optional[str] = None,
    source: str = "HEAD",
) -> bool:
    """Force-push ``branch`` with an explicit lease; return False on failure.

    ``expected_sha`` is the remote SHA the local branch was built from ("" means
    the branch must not exist yet). When None, the remote branch is fetched
    right before pushing so the lease always has a concrete expectation.
    Failures are reported as warnings (never with the command line) so the
    run stays green.
    """
    if expected_sha is None:
        expected_sha = fetch_remote_branch(workspace, branch) or ""
    # Credentials travel via GIT_CONFIG_* env vars, never argv (see #35).
    result = _git_push(
        [f"--force-with-lease=refs/heads/{branch}:{expected_sha}", "origin", f"{source}:refs/heads/{branch}"],
        token,
        cwd=str(workspace),
    )
    if result.returncode != 0:
        warning(
            f"git push of {branch} failed ({_describe_process_failure(result.returncode, result.stderr, [token])}); "
            "the remote branch may have changed during this run. It will be retried on the next run."
        )
        return False
    return True


def delete_remote_branches(
    workspace: Path,
    branches: List[str],
    keep: str,
    token: str,
    inspected_shas: Dict[str, str],
) -> None:
    """Delete remote branches, leased to the tip SHA that was inspected.

    A branch that moved after inspection (or was never inspected) is kept.
    """
    for obsolete_branch in branches:
        expected_sha = inspected_shas.get(obsolete_branch)
        if obsolete_branch == keep or not expected_sha:
            continue
        result = _git_push(
            [
                f"--force-with-lease=refs/heads/{obsolete_branch}:{expected_sha}",
                "origin", f":refs/heads/{obsolete_branch}",
            ],
            token,
            cwd=str(workspace),
        )
        if result.returncode == 0:
            notice(f"Deleted obsolete branch {obsolete_branch}")
        else:
            warning(
                f"Kept obsolete branch {obsolete_branch}: it changed after inspection or could not be deleted"
            )


SEC_TITLE_PREFIX = "sec: "


def build_durable_title(existing_title: Optional[str], resolved: List[Dict[str, Any]]) -> str:
    """Merge package -> version entries from the existing PR title with new ones."""
    entries: Dict[str, str] = {}
    if existing_title and existing_title.lower().startswith(SEC_TITLE_PREFIX):
        for chunk in existing_title[len(SEC_TITLE_PREFIX):].split(","):
            package, sep, version = chunk.strip().partition(" -> ")
            if sep and package.strip() and version.strip():
                entries[package.strip()] = version.strip()
    for item in resolved:
        package = item.get("package")
        version = item.get("target_version")
        if package and version:
            entries[str(package)] = str(version)
    if not entries:
        return "sec: security posture"
    return SEC_TITLE_PREFIX + ", ".join(f"{pkg} -> {ver}" for pkg, ver in entries.items())


def ensure_pr(
    client: GitHubClient,
    repo: str,
    owner: str,
    branch: str,
    base: str,
    *,
    title: Optional[str] = None,
    body: Optional[str] = None,
    labels: Optional[List[str]] = None,
    draft: bool = False,
) -> Dict:
    return sentinel_policy.ensure_pr(
        client,
        repo,
        owner,
        branch,
        base,
        title=title,
        body=body,
        labels=labels,
        draft=draft,
    )


def record_verification(
    client: GitHubClient,
    repo: str,
    pr_number: int,
    status: str,
    head_sha: str,
    run_id: str,
) -> bool:
    """Write the verification marker for ``head_sha`` into the durable PR body.

    Returns True only when a fresh read of the PR shows exactly this marker:
    an API error, or a write GitHub accepted without applying, is a failure.
    """
    marker = sentinel_verification.render_marker(status, head_sha, run_id)
    path = f"/repos/{repo}/pulls/{pr_number}"
    try:
        body = (client.request("GET", path).data or {}).get("body") or ""
        updated = sentinel_verification.upsert_marker(body, marker)
        if updated != body:
            client.request("PATCH", path, data={"body": updated})
            body = (client.request("GET", path).data or {}).get("body") or ""
    except GitHubError as exc:  # type: ignore[name-defined]
        warning(f"Failed to record audit verification on durable PR #{pr_number} (status {exc.status})")
        return False
    if not sentinel_verification.has_marker(body, marker):
        warning(f"Audit verification '{status}' was not applied to durable PR #{pr_number}")
        return False
    notice(f"Recorded audit verification '{status}' for {head_sha[:12]} on durable PR #{pr_number}")
    return True


def maybe_create_configuration_upgrade_pr(
    *,
    workspace: Path,
    repo: str,
    owner: str,
    base_branch: str,
    production_branch: str,
    token: str,
    client: GitHubClient,
    legacy_policy_present: bool,
    settings_policy_present: bool,
    explicit_policy_input: str,
) -> None:
    if not legacy_policy_present or settings_policy_present:
        return
    if not (workspace / ".git").exists():
        warning(
            "Legacy Composer Sentinel policy detected but workspace is not a git repository; skipping configuration upgrade PR"
        )
        return

    try:
        status = run(
            ["git", "status", "--porcelain"],
            cwd=workspace,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:  # pragma: no cover
        warning(f"Unable to inspect git status for configuration upgrade: {_describe_exception(exc, [token])}")
        return

    uncommitted_lines = [line for line in status.stdout.splitlines() if line.strip()]
    tracked_changes = [line for line in uncommitted_lines if not line.startswith("?? ")]

    if tracked_changes:
        warning(
            "Skipping configuration upgrade PR because workspace has uncommitted changes"
        )
        return

    if uncommitted_lines and not tracked_changes:
        notice(
            "Ignoring untracked files while preparing configuration upgrade PR"
        )

    branch_check = run(
        ["git", "ls-remote", "--heads", "origin", CONFIG_UPGRADE_BRANCH],
        cwd=workspace,
        capture_output=True,
    )
    if branch_check.stdout.strip():
        notice(
            "Legacy Composer Sentinel policy detected but configuration upgrade branch already exists; skipping"
        )
        return

    current_ref_proc = run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=workspace,
        capture_output=True,
    )
    current_ref_raw = (current_ref_proc.stdout or "").strip()
    current_ref = current_ref_raw if current_ref_raw and current_ref_raw != "HEAD" else None

    try:
        run(
            ["git", "fetch", "origin", f"+refs/heads/{base_branch}:refs/remotes/origin/{base_branch}"],
            cwd=workspace,
            check=True,
        )
        if base_branch != production_branch:
            run(
                ["git", "fetch", "origin", f"+refs/heads/{production_branch}:refs/remotes/origin/{production_branch}"],
                cwd=workspace,
                check=True,
            )

        run(
            [
                "git",
                "checkout",
                "-B",
                CONFIG_UPGRADE_BRANCH,
                f"origin/{base_branch}",
            ],
            cwd=workspace,
            check=True,
        )

        configure_git_identity(workspace)

        try:
            run(
                [
                    "git",
                    "mv",
                    LEGACY_POLICY_PATH,
                    DEFAULT_POLICY_PATH,
                ],
                cwd=workspace,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            warning(f"Failed to rename legacy policy file for configuration upgrade: {_describe_exception(exc, [token])}")
            return

        post_status = run(
            ["git", "status", "--porcelain"],
            cwd=workspace,
            capture_output=True,
        )
        post_lines = [line for line in post_status.stdout.splitlines() if line.strip()]
        post_tracked_changes = [line for line in post_lines if not line.startswith("?? ")]
        if not post_tracked_changes:
            notice(
                "Configuration upgrade branch produced no changes; skipping PR creation"
            )
            return

        commit_message = "chore: rename composer sentinel policy file"
        run(["git", "commit", "-m", commit_message], cwd=workspace, check=True)

        if not push_branch(workspace, repo, CONFIG_UPGRADE_BRANCH, token, expected_sha=""):
            return

        checklist_items = [
            "- [ ] Verify workflows reference `.github/composer-sentinel-settings.yml`.",
        ]
        explicit_value = explicit_policy_input.strip()
        if explicit_value and explicit_value != DEFAULT_POLICY_PATH:
            checklist_items.append(
                f"- [ ] Update action inputs that still point to `{explicit_value}`."
            )
        checklist = "\n".join(checklist_items)

        pr_body = (
            "## Configuration upgrade\n\n"
            "Composer Sentinel now stores repository policy at `.github/composer-sentinel-settings.yml`.\n"
            "This PR renames the legacy `.github/composer-sentinel.yml` file to the new name so the repository can adopt the updated convention.\n\n"
            "### Next steps\n"
            f"{checklist}\n\n"
            "Sentinel continues to load the legacy filename as a fallback during this migration, but the fallback will be removed in a future release.\n"
            "Please complete the checklist and merge manually once the repository reflects the new configuration path."
        )

        ensure_pr(
            client,
            repo,
            owner,
            CONFIG_UPGRADE_BRANCH,
            base_branch,
            title="chore: rename Composer Sentinel policy file",
            body=pr_body,
        )
        notice(
            "Opened configuration upgrade PR to migrate Composer Sentinel policy file to .github/composer-sentinel-settings.yml"
        )
    except (subprocess.CalledProcessError, GitHubError) as exc:  # type: ignore[name-defined]
        warning(f"Failed to prepare configuration upgrade PR: {_describe_exception(exc, [token])}")
    finally:
        target_ref = current_ref or base_branch
        try:
            run(["git", "checkout", target_ref], cwd=workspace, check=True)
        except subprocess.CalledProcessError as exc:  # pragma: no cover
            warning(f"Failed to restore branch after configuration upgrade attempt: {_describe_exception(exc, [token])}")


def perform_run() -> Outcome:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
    repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
    _validate_repo(repo)
    owner, repo_name = (repo.split("/", 1) + [""])[:2]

    raw_policy_input = (
        os.environ.get("INPUT_POLICY_PATH")
        or os.environ.get("INPUT_POLICY-PATH")
        or ""
    )
    default_policy_candidate = (workspace / DEFAULT_POLICY_PATH).resolve()
    legacy_policy_candidate = (workspace / LEGACY_POLICY_PATH).resolve()

    if raw_policy_input:
        policy_input = raw_policy_input
    elif default_policy_candidate.exists():
        policy_input = DEFAULT_POLICY_PATH
    elif legacy_policy_candidate.exists():
        policy_input = LEGACY_POLICY_PATH
    else:
        policy_input = DEFAULT_POLICY_PATH

    policy_path = (workspace / policy_input).resolve()
    legacy_policy_present = legacy_policy_candidate.exists()
    settings_policy_present = default_policy_candidate.exists()
    using_legacy_policy = policy_input == LEGACY_POLICY_PATH

    policy_data: Dict[str, Any] = {}
    if policy_path.exists():
        try:
            import yaml  # type: ignore

            loaded = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                policy_data = loaded
        except ModuleNotFoundError:
            minimal = minimal_yaml_load(policy_path.read_text(encoding="utf-8"))
            if isinstance(minimal, dict):
                policy_data = minimal
        except Exception as exc:  # pragma: no cover
            try:
                proc = run_command(
                    ["yq", "-o=json", str(policy_path)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                if proc.stdout.strip():
                    parsed = json.loads(proc.stdout)
                    if isinstance(parsed, dict):
                        policy_data = parsed
            except Exception:
                warning(f"Failed to parse policy file {policy_path}: {exc}")

    def extract_pr_base(data: Dict[str, Any]) -> Optional[str]:
        pr_section = data.get("pr") if isinstance(data, dict) else None
        if isinstance(pr_section, dict):
            base = pr_section.get("base")
            if isinstance(base, str) and base.strip():
                return base.strip()
        return None

    def extract_production_branch(data: Dict[str, Any]) -> Optional[str]:
        production_section = data.get("production") if isinstance(data, dict) else None
        if isinstance(production_section, dict):
            branch = production_section.get("branch")
            if isinstance(branch, str) and branch.strip():
                return branch.strip()
        return None

    def extract_workflow_sync(data: Dict[str, Any]) -> bool:
        production_section = data.get("production") if isinstance(data, dict) else None
        if isinstance(production_section, dict):
            flag = production_section.get("workflow_sync")
            if isinstance(flag, bool):
                return flag
        return False

    def extract_branch_prefix(data: Dict[str, Any]) -> Optional[str]:
        pr_section = data.get("pr") if isinstance(data, dict) else None
        if isinstance(pr_section, dict):
            prefix = pr_section.get("branch_prefix")
            if isinstance(prefix, str) and prefix.strip():
                return prefix.strip()
        return None

    def extract_runtime_php_version(data: Dict[str, Any]) -> Optional[str]:
        runtime_block = data.get("runtime") if isinstance(data, dict) else None
        if not isinstance(runtime_block, dict):
            return None
        php_block = runtime_block.get("php")
        if not isinstance(php_block, dict):
            return None
        version = php_block.get("version")
        if isinstance(version, (str, int, float)):
            candidate = str(version).strip()
            return candidate or None
        return None

    primary_package_hint: Optional[str] = None
    branches_to_delete: List[str] = []
    runtime_php_version = extract_runtime_php_version(policy_data)
    runtime_info: Dict[str, Any] = {}
    if runtime_php_version:
        runtime_info["requested"] = runtime_php_version

    git_actor_username: Optional[str] = None
    git_actor_email: Optional[str] = None
    git_actor_token_secret: Optional[str] = None
    git_actor_token_value: Optional[str] = None

    git_block = policy_data.get("git") if isinstance(policy_data, dict) else None
    if isinstance(git_block, dict):
        actor_block = git_block.get("actor")
        if isinstance(actor_block, dict):
            username_val = actor_block.get("username")
            email_val = actor_block.get("email")
            token_secret_val = actor_block.get("token_secret")
            if isinstance(username_val, str) and username_val.strip():
                git_actor_username = username_val.strip()
            if isinstance(email_val, str) and email_val.strip():
                git_actor_email = email_val.strip()
            if isinstance(token_secret_val, str) and token_secret_val.strip():
                candidate_name = token_secret_val.strip()
                if _is_allowed_token_env(candidate_name):
                    git_actor_token_secret = candidate_name
                else:
                    warning(
                        f"token_secret '{candidate_name}' is not in the allowed pattern; ignoring"
                    )

    if git_actor_username and git_actor_email and not git_actor_token_secret:
        git_actor_token_secret = DEFAULT_ACTOR_TOKEN_SECRET

    if git_actor_username and not os.environ.get("SENTINEL_GIT_NAME"):
        os.environ["SENTINEL_GIT_NAME"] = git_actor_username
    if git_actor_email and not os.environ.get("SENTINEL_GIT_EMAIL"):
        os.environ["SENTINEL_GIT_EMAIL"] = git_actor_email

    if git_actor_token_secret:
        git_actor_token_value = os.environ.get(git_actor_token_secret)
        if git_actor_token_value:
            message = "Using policy-configured git actor "
            message += git_actor_username or "(username unspecified)"
            message += f" with token secret '{git_actor_token_secret}'"
            if git_actor_token_secret == DEFAULT_ACTOR_TOKEN_SECRET:
                message += " (default)"
            notice(message)
        else:
            warning(
                f"Policy requests git actor token '{git_actor_token_secret}' but environment variable is unset"
            )

    policy_pr_base = extract_pr_base(policy_data)
    if policy_pr_base:
        notice(
            f"Policy {policy_input} sets durable PR base branch '{policy_pr_base}'"
        )

    production_branch_policy = extract_production_branch(policy_data)
    if production_branch_policy:
        notice(f"Policy {policy_input} selects production branch '{production_branch_policy}'")

    workflow_sync_policy = extract_workflow_sync(policy_data)
    if workflow_sync_policy:
        notice("Production workflow sync enforcement enabled by policy")

    branch_prefix = extract_branch_prefix(policy_data) or DEFAULT_BRANCH_PREFIX
    if branch_prefix:
        notice(f"Using durable branch prefix '{branch_prefix}'")

    policy_max_bump = sentinel_policy.max_bump(policy_data)
    notice(f"Policy max bump set to '{policy_max_bump}'")
    policy_include_dev = sentinel_policy.include_dev(policy_data)
    if not policy_include_dev:
        notice("mode.include_dev is false; require-dev packages are not audited or remediated")

    merge_policy_block = policy_data.get("merge_policy") if isinstance(policy_data, dict) else None
    allow_auto_merge_policy = False
    force_auto_merge_policy = False
    if isinstance(merge_policy_block, dict):
        allow_val = merge_policy_block.get("allow_auto_merge")
        if isinstance(allow_val, bool):
            allow_auto_merge_policy = allow_val
        force_val = merge_policy_block.get("force")
        if isinstance(force_val, bool):
            force_auto_merge_policy = force_val

    if force_auto_merge_policy:
        notice("Automerge force mode enabled by policy")
    elif allow_auto_merge_policy:
        notice("Automerge allowed by policy")
    else:
        notice("Automerge disabled by policy")

    policy_strategy = sentinel_policy.strategy(policy_data)
    policy_abandoned_mode = sentinel_policy.abandoned_mode(policy_data)
    policy_min_severity = sentinel_policy.min_severity(policy_data)
    policy_exclude_packages, policy_only_packages = sentinel_policy.package_filters(policy_data)
    policy_pr_settings = sentinel_policy.pr_settings(policy_data)
    renovate_settings = sentinel_policy.renovate_guard_settings(
        policy_data,
        os.environ.get("INPUT_RENOVATE_GUARD_MODE")
        or os.environ.get("INPUT_RENOVATE-GUARD-MODE")
        or "",
    )
    notice(f"Remediation strategy '{policy_strategy}' selected by policy")
    if policy_min_severity:
        notice(f"Only remediating advisories with severity '{policy_min_severity}' or higher")
    if policy_exclude_packages:
        notice("Excluding packages: " + ", ".join(policy_exclude_packages))
    if policy_only_packages:
        notice("Restricting remediation to packages: " + ", ".join(policy_only_packages))
    notice(f"Renovate guard mode '{renovate_settings['mode']}'")

    renovate_signals: Dict[str, Any] = {}
    abandoned_packages: Dict[str, str] = {}
    excluded_guard_warnings: List[str] = []
    policy_skipped: List[Dict[str, Any]] = []

    def build_extras() -> Dict[str, Any]:
        return {
            "renovate_guard_mode": renovate_settings["mode"],
            "renovate_signals": renovate_signals,
            "pr_settings": policy_pr_settings,
            "abandoned": {"mode": policy_abandoned_mode, "packages": abandoned_packages},
        }

    input_branch = (
        os.environ.get("INPUT_PRODUCTION_BRANCH")
        or os.environ.get("INPUT_PRODUCTION-BRANCH")
        or ""
    ).strip()
    if (
        input_branch
        and input_branch.lower() != DEFAULT_PRODUCTION_BRANCH.lower()
    ):
        notice(f"Action input production branch override '{input_branch}' detected")

    if input_branch and (
        input_branch.lower() != DEFAULT_PRODUCTION_BRANCH.lower()
        or not production_branch_policy
        or production_branch_policy.lower() == DEFAULT_PRODUCTION_BRANCH.lower()
    ):
        production_branch = input_branch
    elif production_branch_policy:
        production_branch = production_branch_policy
    else:
        production_branch = DEFAULT_PRODUCTION_BRANCH

    durable_base_branch = policy_pr_base or production_branch

    if durable_base_branch != production_branch:
        notice(
            f"Durable PR base '{durable_base_branch}' differs from production branch '{production_branch}'"
        )

    if workflow_sync_policy and durable_base_branch != production_branch:
        workflow_paths = [
            workspace / ".github" / "workflows" / "composer-sentinel-sync.yml",
            workspace / ".github" / "workflows" / "sentinel-sync.yml",
        ]
        if not any(candidate.exists() for candidate in workflow_paths):
            print(
                "::error::Policy requires .github/workflows/composer-sentinel-sync.yml when production.branch differs from pr.base (legacy .github/workflows/sentinel-sync.yml is also accepted)",
                file=sys.stderr,
                flush=True,
            )
            raise SystemExit(67)

    def sanitize_branch_component(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9._-]", "_", value)

    default_branch_component = sanitize_branch_component("composer-sentinel")
    branch_name = f"{branch_prefix}{default_branch_component}"

    legacy_branch_candidate: Optional[str] = None
    if repo_name:
        repo_component = sanitize_branch_component(repo_name)
        candidate = f"{branch_prefix}{repo_component}"
        if candidate != branch_name:
            legacy_branch_candidate = candidate

    notice(f"Using base branch '{durable_base_branch}' for durable PR operations")

    composer_json = workspace / "composer.json"
    composer_lock = workspace / "composer.lock"

    api_token = git_actor_token_value or os.environ.get("GITHUB_TOKEN")
    _mask_secret(api_token)
    existing_pr_data: Optional[Dict[str, Any]] = None
    # True only when GitHub confirmed whether an open durable PR exists.
    pr_lookup_ok = False
    client: Optional[GitHubClient] = None
    if api_token:
        head_ref = f"{owner}:{branch_name}"
        client = GitHubClient(
            token=api_token,
            api_url=os.environ.get("GITHUB_API_URL", "https://api.github.com"),
        )
        maybe_create_configuration_upgrade_pr(
            workspace=workspace,
            repo=repo,
            owner=owner,
            base_branch=durable_base_branch,
            production_branch=production_branch,
            token=api_token,
            client=client,
            legacy_policy_present=legacy_policy_present,
            settings_policy_present=settings_policy_present,
            explicit_policy_input=raw_policy_input,
        )
        try:
            response = client.request(
                "GET",
                f"/repos/{repo}/pulls",
                params={"head": head_ref, "state": "open"},
            )
            pulls = response.data if isinstance(response.data, list) else []
            pr_lookup_ok = True
            if pulls:
                existing_pr_data = pulls[0]
                notice(
                    f"Detected existing durable PR #{existing_pr_data.get('number')} ({head_ref}); updating it in place"
                )
        except GitHubError as exc:  # type: ignore[name-defined]
            warning(
                f"Failed to query existing durable PRs (status {exc.status}); "
                "keeping the existing durable branch as-is"
            )
        # The guard also applies to runs that update an open durable PR.
        if renovate_settings["mode"] in {"warn", "block"}:
            try:
                renovate_signals = sentinel_policy.collect_renovate_signals(
                    client,
                    repo,
                    labels_to_detect=renovate_settings["labels_to_detect"],
                    branch_prefixes=renovate_settings["branch_prefixes"],
                )
            except GitHubError as exc:  # type: ignore[name-defined]
                warning(f"Failed to query open Renovate pull requests: {exc}")
    else:
        if legacy_policy_present and not settings_policy_present:
            warning(
                "Legacy Composer Sentinel policy detected but authentication token is unavailable; cannot open configuration upgrade PR"
            )

    if renovate_settings["mode"] == "block" and renovate_signals.get("open_prs"):
        warning(
            f"Renovate guard blocked remediation: {len(renovate_signals['open_prs'])} open Renovate pull request(s)"
        )
        return Outcome(
            resolved=[],
            skipped=[],
            unknown=[],
            branch=branch_name,
            pr_base=durable_base_branch,
            pr_title=None,
            pr_number=None,
            pr_url=None,
            pr_status="blocked-renovate",
            sync_status="clean",
            composer_version=None,
            runtime=runtime_info,
            production_branch=production_branch,
            production_workflow_sync=workflow_sync_policy,
            git_actor=git_actor_username,
            git_actor_token_secret=git_actor_token_secret,
            git_actor_token_present=bool(api_token),
            allow_auto_merge=allow_auto_merge_policy,
            force_auto_merge=force_auto_merge_policy,
            extras=build_extras(),
        )

    php_requirement = runtime_php_version
    php_requirement_source = "policy" if runtime_php_version else None
    composer_requirements: Dict[str, Any] = {}
    if composer_json.exists():
        try:
            composer_data = json.loads(composer_json.read_text(encoding="utf-8"))
            if isinstance(composer_data, dict):
                config = composer_data.get("config") or {}
                if isinstance(config, dict):
                    platform = config.get("platform") or {}
                    if isinstance(platform, dict):
                        candidate = platform.get("php")
                        if candidate and not php_requirement:
                            php_requirement = candidate
                            php_requirement_source = "composer-config"
                require_section = composer_data.get("require") or {}
                if isinstance(require_section, dict):
                    composer_requirements = require_section
        except json.JSONDecodeError as exc:
            warning(f"Failed to parse composer.json: {exc}")

    if not php_requirement and composer_lock.exists():
        try:
            lock_data = json.loads(composer_lock.read_text(encoding="utf-8"))
            platform = lock_data.get("platform") or {}
            if isinstance(platform, dict):
                candidate = platform.get("php")
                if candidate:
                    php_requirement = candidate
                    php_requirement_source = "composer-lock"
        except json.JSONDecodeError:
            pass

    if php_requirement and "requested" not in runtime_info:
        runtime_info["requested"] = str(php_requirement)
    if php_requirement_source:
        runtime_info["source"] = php_requirement_source

    def list_php_alternatives() -> List[str]:
        try:
            proc = run_command(
                ["update-alternatives", "--list", "php"],
                capture_output=True,
                text=True,
                check=True,
            )
            return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except (subprocess.CalledProcessError, FileNotFoundError):
            return []

    php_alternatives = list_php_alternatives()

    def install_php_runtime(requirement: Optional[str]) -> bool:
        if not requirement:
            return False
        match = re.search(r"(\d+)\.(\d+)", str(requirement))
        if not match:
            return False
        major, minor = match.groups()
        version_label = f"{major}.{minor}"
        packages = [
            f"php{version_label}-cli",
            f"php{version_label}-zip",
            f"php{version_label}-xml",
            f"php{version_label}-curl",
            f"php{version_label}-gd",
            f"php{version_label}-mbstring",
            f"php{version_label}-intl",
        ]
        warning(
            f"PHP {version_label} is not bundled in the Composer Sentinel image; "
            "falling back to a runtime apt-get install. This adds several minutes "
            "and depends on third-party package mirrors. Pin runtime.php to a bundled "
            "version (8.2, 8.3, 8.4) or set SENTINEL_SKIP_RUNTIME_INSTALL=1 to disable."
        )
        try:
            run_command(
                ["apt-get", "update"],
                check=True,
                capture_output=True,
                text=True,
            )
            run_command(
                ["apt-get", "install", "-y", "--no-install-recommends", *packages],
                check=True,
                capture_output=True,
                text=True,
            )
            priority = int(major) * 10 + int(minor)
            alternative_path = f"/usr/bin/php{version_label}"
            if Path(alternative_path).exists():
                run_command(
                    [
                        "update-alternatives",
                        "--install",
                        "/usr/bin/php",
                        "php",
                        alternative_path,
                        str(priority),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                )
            return True
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            detail = (
                exc.stderr.strip()
                if isinstance(exc, subprocess.CalledProcessError) and exc.stderr
                else str(exc)
            )
            warning(
                "Failed to install requested PHP runtime "
                + f"{version_label}: {detail}"
            )
        return False

    def select_php_binary(requirement: Optional[str]) -> Optional[str]:
        nonlocal php_alternatives
        if requirement:
            match = re.search(r"\d+\.\d+(?:\.\d+)?", requirement)
            if match:
                version = match.group(0)
                parts = version.split(".")
                major = parts[0]
                minor = parts[1] if len(parts) > 1 else "0"
                patch = parts[2] if len(parts) > 2 else None
                candidates = []
                if patch:
                    candidates.append(f"/usr/bin/php{major}.{minor}.{patch}")
                candidates.extend([
                    f"/usr/bin/php{major}.{minor}",
                    f"/usr/bin/php{major}{minor}",
                ])
                for candidate in candidates:
                    if candidate and (candidate in php_alternatives or Path(candidate).exists()):
                        return candidate
                for alternative in php_alternatives:
                    candidate = alternative.lower()
                    if f"php{major}.{minor}" in candidate or f"php{major}{minor}" in candidate:
                        return alternative
                    if f"{major}.{minor}" in candidate:
                        return alternative
        return php_alternatives[0] if php_alternatives else None

    desired_php = select_php_binary(php_requirement)
    skip_runtime_install = (os.environ.get("SENTINEL_SKIP_RUNTIME_INSTALL") or "").lower()
    skip_install = skip_runtime_install in {"1", "true", "yes"}
    if skip_install:
        notice("Skipping PHP runtime installation per SENTINEL_SKIP_RUNTIME_INSTALL")
    if not desired_php and php_requirement and not skip_install:
        if install_php_runtime(php_requirement):
            php_alternatives = list_php_alternatives()
            desired_php = select_php_binary(php_requirement)
    if desired_php:
        try:
            run_command(
                ["update-alternatives", "--set", "php", desired_php],
                check=True,
                capture_output=True,
                text=True,
            )
            notice(f"Switched PHP runtime to {desired_php} for Composer operations")
            runtime_info["binary"] = desired_php
            try:
                version_proc = run_command(
                    ["php", "--version"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                first_line = (version_proc.stdout or "").strip().splitlines()[0]
                match = re.search(r"PHP\s+(\d+\.\d+(?:\.\d+)?)", first_line)
                if match:
                    runtime_info["php"] = match.group(1)
                else:
                    runtime_info["php"] = first_line
            except subprocess.CalledProcessError as exc:
                warning(
                    f"Failed to determine active PHP version: {exc.stderr.strip() if exc.stderr else exc}"
                )
        except subprocess.CalledProcessError as exc:
            warning(f"Failed to switch PHP binary to {desired_php}: {exc.stderr or exc}")
    else:
        if php_requirement:
            warning(f"Could not resolve PHP interpreter for requirement '{php_requirement}'")

    if "php" not in runtime_info and php_requirement:
        version_match = re.search(r"\d+\.\d+(?:\.\d+)?", str(php_requirement))
        runtime_info["php"] = version_match.group(0) if version_match else str(php_requirement)

    # Retire branches left by older releases: the per-repo branch
    # (<prefix><repo>) and renamed branches (<prefix><vendor>_<package>
    # [_<version>][_<N>pkgs]) named after a package in composer.lock. A branch
    # is retired only when its tip commit carries the Sentinel commit subject
    # and both author and committer match the Sentinel git identity.
    renamed_legacy_branches: List[str] = []
    legacy_branch_shas: Dict[str, str] = {}
    if client and (workspace / ".git").exists():
        expected_name = os.environ.get("SENTINEL_GIT_NAME", "Composer Sentinel").strip().lower()
        expected_email = os.environ.get("SENTINEL_GIT_EMAIL", "security-bot@truecms.invalid").strip().lower()

        def is_sentinel_commit(sha: str, candidate: str) -> bool:
            try:
                data = client.request("GET", f"/repos/{repo}/commits/{sha}").data or {}
            except GitHubError as exc:  # type: ignore[name-defined]
                warning(f"Could not inspect branch '{candidate}' (status {exc.status}); leaving it in place")
                return False
            commit = data.get("commit") or {}
            if not str(commit.get("message") or "").startswith(SENTINEL_COMMIT_SUBJECT):
                return False
            for role in ("author", "committer"):
                person = commit.get(role) or {}
                if (
                    str(person.get("name") or "").strip().lower() != expected_name
                    or str(person.get("email") or "").strip().lower() != expected_email
                ):
                    return False
            return True

        package_components = {
            sanitize_branch_component(name.replace("/", "_"))
            for name in load_lock_versions(composer_lock)
        }
        suffix_pattern = re.compile(r"^(?:\d+pkgs|v?\d[A-Za-z0-9.-]*(?:_\d+pkgs)?|dev-[A-Za-z0-9._-]+)$")

        def is_renamed_branch(candidate: str) -> bool:
            if not candidate.startswith(branch_prefix):
                return False
            rest = candidate[len(branch_prefix):]
            for component in package_components:
                if rest == component:
                    return True
                if rest.startswith(component + "_") and suffix_pattern.match(rest[len(component) + 1:]):
                    return True
            return False

        heads = run(
            ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch_prefix}*"],
            cwd=workspace,
            capture_output=True,
        )
        for line in (heads.stdout or "").splitlines():
            sha, _, ref = line.partition("\t")
            candidate = ref.strip()[len("refs/heads/"):]
            if not candidate or candidate in {branch_name, CONFIG_UPGRADE_BRANCH}:
                continue
            if candidate == legacy_branch_candidate:
                if is_sentinel_commit(sha.strip(), candidate):
                    notice(f"Found legacy durable branch '{candidate}'; marking for retirement")
                    branches_to_delete.append(candidate)
                    legacy_branch_shas[candidate] = sha.strip()
            elif is_renamed_branch(candidate) and is_sentinel_commit(sha.strip(), candidate):
                notice(f"Found renamed legacy durable branch '{candidate}'; marking for retirement")
                renamed_legacy_branches.append(candidate)
                legacy_branch_shas[candidate] = sha.strip()

    remote_branch_sha: Optional[str] = None
    if not (workspace / ".git").exists():
        warning("Workspace is not a git repository; skipping durable branch operations")
        sync_status = "detached"
    else:
        sync_status, remote_branch_sha = ensure_branch(
            workspace,
            branch_name,
            durable_base_branch,
            production_branch,
            repo,
            api_token,
            reuse_existing=bool(existing_pr_data) or not pr_lookup_ok,
        )
        if existing_pr_data and not remote_branch_sha:
            warning(
                f"Durable PR #{existing_pr_data.get('number')} is open but branch '{branch_name}' was not found on the remote"
            )

    # Withdraw the previous verification before auditing: the open durable PR
    # carries a confirmed pending record from here on, so a run that fails
    # later (or cannot publish its result) never leaves an earlier "passed"
    # record eligible for automerge. When that cannot be confirmed - or when
    # GitHub could not say whether a durable PR is open - stop before any
    # audit, Composer update or push.
    pending_recorded = False
    if api_token and client and (existing_pr_data or not pr_lookup_ok):
        if existing_pr_data and existing_pr_data.get("number"):
            pending_head = remote_branch_sha or str((existing_pr_data.get("head") or {}).get("sha") or "")
            pending_recorded = record_verification(
                client,
                repo,
                int(existing_pr_data["number"]),
                sentinel_verification.STATUS_PENDING,
                pending_head,
                os.environ.get("GITHUB_RUN_ID", "0"),
            )
            problem = (
                f"Could not withdraw the previous audit verification on durable PR "
                f"#{existing_pr_data['number']}; stopped before auditing so an earlier result "
                "cannot be reused. Re-run once the pull request body can be updated."
            )
        else:
            problem = (
                "Could not determine whether a durable PR is open, so its previous audit "
                "verification cannot be withdrawn; stopped before auditing."
            )
        if not pending_recorded:
            warning(problem)
            return Outcome(
                resolved=[],
                skipped=[],
                unknown=[],
                branch=branch_name,
                pr_base=durable_base_branch,
                pr_title=(existing_pr_data or {}).get("title") or None,
                pr_number=(existing_pr_data or {}).get("number"),
                pr_url=(existing_pr_data or {}).get("html_url"),
                pr_status="verification-blocked",
                sync_status=sync_status,
                composer_version=None,
                runtime=runtime_info,
                production_branch=production_branch,
                production_workflow_sync=workflow_sync_policy,
                git_actor=git_actor_username,
                git_actor_token_secret=git_actor_token_secret,
                git_actor_token_present=bool(git_actor_token_value),
                allow_auto_merge=allow_auto_merge_policy,
                force_auto_merge=force_auto_merge_policy,
                extras=build_extras(),
                warnings=[problem],
                verification={
                    "status": sentinel_verification.STATUS_FAILED,
                    "errors": [problem],
                    "head_sha": None,
                    "recorded": False,
                    "merge_blocked": False,
                },
            )

    if composer_json.exists():
        notice(f"composer.json located at {composer_json}")
    else:
        warning("composer.json not found; skipping remediation")

    versions_before = load_lock_versions(composer_lock)

    composer_path = shutil.which("composer")
    if not composer_path:
        warning("Composer executable not available; audit skipped")
        composer_version = None
    else:
        composer_version = run(["composer", "--version", "--no-plugins"], cwd=workspace, capture_output=True).stdout.strip()
        notice(composer_version)

    # Audit failures (as opposed to clean audits) recorded during this run.
    verification_errors: List[str] = []

    def collect_audit_results(phase: str) -> Optional[Dict[str, Dict[str, Any]]]:
        """Return advisories from ``composer audit``, or None when it failed.

        None (unlike an empty mapping) means the lockfile could not be
        verified: the error is recorded and nothing may be treated as fixed.
        """
        if not composer_json.exists():
            return {}

        def failed(reason: str) -> None:
            message = f"{phase} audit failed: {reason}"
            warning(message)
            verification_errors.append(message)

        # A missing or malformed lock is a failed verification, never an
        # "empty" lock: only a lock whose package lists could be inspected
        # may skip the Composer audit below.
        if not composer_lock.exists():
            failed("composer.lock not found")
            return None
        locked, lock_problem = lock_policy.read_locked_packages(composer_lock)
        if locked is None:
            failed(f"composer.lock {lock_problem}")
            return None
        if not any(policy_include_dev or not e.dev for e in locked.values()):
            # Composer prints no JSON for an empty lock; there is nothing to audit.
            if phase == "Initial":
                warning("composer.lock lists no packages to audit; ensure composer.lock is complete and committed")
            return {}
        if not composer_path:
            failed("Composer executable not available")
            return None
        # Audit composer.lock directly. Remediation runs with --no-install, so
        # vendor/ (if present at all) never reflects the updated lockfile; one
        # --locked call per phase is both cheaper and authoritative.
        proc = run(
            [
                "composer",
                "audit",
                "--format=json",
                "--no-interaction",
                "--no-plugins",
                # Override the project's audit.abandoned setting so the JSON
                # always carries the abandoned block Sentinel needs to inspect.
                *(["--abandoned=report"] if policy_abandoned_mode != "ignore" else []),
                "--locked",
                *([] if policy_include_dev else ["--no-dev"]),
            ],
            cwd=workspace,
            capture_output=True,
        )
        result = evaluate_audit(proc.returncode, proc.stdout or "", proc.stderr or "")
        if not result.ok:
            failed(result.error)
            return None
        if policy_abandoned_mode != "ignore":
            abandoned_packages.update(result.abandoned)
        return dict(result.advisories)

    def fetch_available_versions(package: str) -> List[str]:
        proc = run(
            [
                "composer",
                "show",
                package,
                "--all",
                "--format=json",
                "--no-plugins",
            ],
            cwd=workspace,
            capture_output=True,
        )
        if proc.returncode != 0:
            warning(
                f"composer show {package} failed (exit {proc.returncode}): {proc.stderr.strip()[:240]}"
            )
            return []
        try:
            data = json.loads(proc.stdout)
            versions = data.get("versions") or []
            return [v for v in versions if isinstance(v, str)]
        except json.JSONDecodeError as exc:
            warning(f"Failed to parse composer show output for {package}: {exc}")
            return []

    def select_target_version(
        current_version: str,
        available_versions: List[str],
        max_bump: str,
        advisory: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        items = package_advisories(advisory or {})
        return remediation_select_target_version(
            current_version,
            available_versions,
            max_bump,
            affected=[str(i.get("affected_versions") or "") for i in items if i.get("affected_versions")],
            patched=[str(i.get("patched_versions") or "") for i in items if i.get("patched_versions")],
        )

    def skip_advisories(
        package_name: str,
        advisory: Dict[str, Any],
        reason: str,
        justification: str,
    ) -> None:
        for item in package_advisories(advisory):
            skipped_advisory_keys.add(
                (package_name, str(item.get("advisory_id") or "unknown-advisory"))
            )
            skipped.append(
                {
                    "package": package_name,
                    **advisory_report_fields(item),
                    "reason": reason,
                    "justification": justification,
                }
            )

    def snapshot_composer_files() -> Dict[Path, Optional[bytes]]:
        return {
            path: (path.read_bytes() if path.exists() else None)
            for path in (composer_json, composer_lock)
        }

    def restore_composer_files(snapshot: Dict[Path, Optional[bytes]]) -> None:
        for path, content in snapshot.items():
            if content is None:
                path.unlink(missing_ok=True)
            elif not path.exists() or path.read_bytes() != content:
                path.write_bytes(content)

    def lock_problems(
        before: Optional[Dict[str, Any]],
    ) -> Tuple[List[str], List[str]]:
        return lock_policy.lock_violations(
            before,
            lock_policy.load_locked_packages(composer_lock),
            max_bump=policy_max_bump,
            exclude_patterns=policy_exclude_packages,
        )

    def describe_problems(excluded: List[str], violations: List[str]) -> str:
        parts = []
        if excluded:
            parts.append(f"packages matched by filters.exclude_packages ({'; '.join(excluded)})")
        if violations:
            parts.append(f"packages beyond mode.max_bump '{policy_max_bump}' ({'; '.join(violations)})")
        return " and ".join(parts)

    def run_composer_guarded(cmd: List[str], retry_cmd: List[str]) -> subprocess.CompletedProcess:
        """Run a Composer update/require whose lockfile result must satisfy policy.

        Every package that changes in composer.lock - including shared
        dependencies moved by ``--with-all-dependencies`` - is checked against
        filters.exclude_packages and mode.max_bump (see ``lock_policy``). On a
        violation composer.json/composer.lock are restored byte for byte and
        the command is retried without the flag; if the retry still violates
        policy (or fails), the files are restored again and a failure returned.
        """
        snapshot = snapshot_composer_files()
        before = lock_policy.load_locked_packages(composer_lock)
        proc = run(cmd, cwd=workspace, capture_output=True)
        if proc.returncode != 0:
            restore_composer_files(snapshot)
            return proc
        excluded, violations = lock_problems(before)
        if not excluded and not violations:
            return proc
        problems = describe_problems(excluded, violations)
        warning(
            f"composer {cmd[1]} changed {problems}; "
            "reverting and retrying without updating all dependencies"
        )
        restore_composer_files(snapshot)
        proc = run(retry_cmd, cwd=workspace, capture_output=True)
        if proc.returncode == 0:
            retry_excluded, retry_violations = lock_problems(before)
            if not retry_excluded and not retry_violations:
                if excluded and not violations:
                    message = (
                        f"Kept filters.exclude_packages unchanged by retrying composer {cmd[1]} "
                        f"without all dependencies (would have changed: {'; '.join(excluded)})"
                    )
                else:
                    message = (
                        f"Kept composer.lock within policy by retrying composer {cmd[1]} "
                        f"without all dependencies (would have changed {problems})"
                    )
                excluded_guard_warnings.append(message)
                notice(message)
                return proc
            problems = describe_problems(retry_excluded, retry_violations)
        restore_composer_files(snapshot)
        message = f"composer {cmd[1]} reverted: it would change {problems}"
        excluded_guard_warnings.append(message)
        warning(message)
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr=message)

    def attempt_require_adjustment(
        package: str,
        advisory: Dict[str, str],
        current_version: Optional[str],
    ) -> Optional[str]:
        if not current_version:
            warning(
                f"Cannot adjust requirement for {package}: current version unknown"
            )
            return None
        existing_constraint = str(composer_requirements.get(package, ""))
        available_versions = fetch_available_versions(package)
        target_version = select_target_version(
            current_version, available_versions, policy_max_bump, advisory
        )
        if not target_version:
            warning(
                f"No permissible upgrade found for {package} within max bump '{policy_max_bump}'"
            )
            skip_advisories(
                package,
                advisory,
                "pinned-version",
                f"Constraint '{existing_constraint}' prevents a fixing upgrade within {policy_max_bump} bump",
            )
            return None
        notice(
            f"Running composer require {package}:{target_version} (previous constraint '{existing_constraint}')"
        )
        # Keep a require-dev root in require-dev instead of moving it to require.
        dev_root = package.lower() in load_root_requires(composer_json)[1]
        require_cmd = [
            "composer",
            "require",
            f"{package}:{target_version}",
            "--update-with-all-dependencies",
            "--no-install",
            "--no-interaction",
            "--no-progress",
            "--no-scripts",
            "--no-plugins",
        ] + (["--dev"] if dev_root else [])
        require_proc = run_composer_guarded(
            require_cmd, [arg for arg in require_cmd if arg != "--update-with-all-dependencies"]
        )
        if require_proc.returncode != 0:
            warning(
                f"composer require for {package} failed (exit {require_proc.returncode}): {require_proc.stderr.strip()[:240]}"
            )
            skip_advisories(
                package,
                advisory,
                "require-failed",
                (require_proc.stderr or require_proc.stdout).strip()[:240],
            )
            return None
        notice(
            f"composer require for {package} succeeded with target version {target_version}"
        )
        return target_version

    # Composer files as checked out, restored if the run cannot be verified.
    pre_remediation_snapshot = snapshot_composer_files()
    initial_audit = collect_audit_results("Initial")
    audit_initial: Dict[str, Dict[str, Any]] = initial_audit or {}
    vulnerabilities, policy_skipped = sentinel_policy.filter_advisories(audit_initial, policy_data)
    if not policy_include_dev:
        # composer audit --no-dev already omits these; never remediate one anyway.
        dev_only = set(lock_policy.dev_only_packages(composer_lock))
        for package in sorted(p for p in vulnerabilities if p.lower() in dev_only):
            advisory = vulnerabilities.pop(package)
            policy_skipped.append(
                {
                    "package": package,
                    "advisory_id": advisory.get("advisory_id", ""),
                    "severity": advisory.get("severity", "unknown"),
                    "reason": "dev-dependency",
                    "justification": "Development-only package; mode.include_dev is false",
                }
            )
    for entry in policy_skipped:
        notice(
            f"Policy skipped advisory {entry['advisory_id']} for {entry['package']} ({entry['reason']})"
        )
    policy_skipped_packages = {entry["package"] for entry in policy_skipped}

    if vulnerabilities:
        for package, advisory in vulnerabilities.items():
            for item in package_advisories(advisory):
                notice(
                    f"Detected advisory {item.get('advisory_id')} for {package} (severity {item.get('severity', 'unknown')})"
                )
        primary_package_hint = sorted(vulnerabilities.keys())[0]
    elif initial_audit is None:
        notice("Skipping remediation because the initial composer audit failed")
    else:
        notice("No composer advisories detected; nothing to remediate")

    resolved: List[Dict] = []
    skipped: List[Dict] = []
    skipped_advisory_keys: Set[Tuple[str, str]] = set()
    for entry in policy_skipped:
        skip_advisories(
            entry["package"],
            audit_initial.get(entry["package"]) or entry,
            entry["reason"],
            entry["justification"],
        )
    initial_vulnerabilities = dict(vulnerabilities)
    warnings_list: List[str] = []
    parent_mappings: List[Dict[str, Any]] = []

    if vulnerabilities and composer_path:
        # T007/T008: compute explicit update targets based on parent mapping
        # Load root sets and reverse dependency graph
        roots_req, roots_dev = load_root_requires(composer_json)
        # require-dev roots are only update targets when mode.include_dev is true.
        root_union: Set[str] = set(roots_req) | (set(roots_dev) if policy_include_dev else set())
        revdep = build_revdep_graph(composer_lock)

        parent_mode_raw = (os.environ.get("SENTINEL_PARENT_REMEDIATION") or "auto").strip().lower()
        parent_mode = "off" if parent_mode_raw in {"off", "disabled", "0", "false", "no"} else "auto"

        target_set: Set[str] = set()
        mapping_log: List[str] = []
        for pkg in sorted(vulnerabilities.keys()):
            targets = map_to_parent_targets(pkg, root_union, revdep) if parent_mode == "auto" else [pkg]
            if policy_exclude_packages and targets:
                allowed_targets = [
                    t for t in targets if not sentinel_policy.matches_any(t, policy_exclude_packages)
                ]
                if not allowed_targets:
                    skip_advisories(
                        pkg,
                        vulnerabilities[pkg],
                        "excluded-package",
                        "Every remediation target matched filters.exclude_packages: " + ", ".join(targets),
                    )
                    policy_skipped_packages.add(pkg)
                    continue
                targets = allowed_targets
            for t in targets:
                if t:
                    target_set.add(t)
            if parent_mode == "auto":
                mapping_log.append(f"{pkg} -> {', '.join(sorted(targets)) if targets else '(none)'}")
                # T012: capture mapping rationale for downstream summary/contracts
                nearest = find_nearest_root_parents(pkg, revdep, root_union)
                # Special-case Drupal heuristic explanation
                if pkg == "drupal/core" and "drupal/core-recommended" in root_union and targets:
                    chosen = "drupal/core-recommended"
                    alternatives = ["drupal/core"]
                    explanation = "drupal meta-package heuristic: update core-recommended and core"
                else:
                    chosen = (sorted(targets)[0] if targets else "")
                    alternatives = [p for p, d in nearest if p != chosen]
                    distance = None
                    for p, d in nearest:
                        if p == chosen:
                            distance = d
                            break
                    explanation = (
                        f"nearest root parent at distance {distance}"
                        if distance is not None
                        else (
                            "package is a root requirement" if chosen == pkg else "no root parent found; fallback to leaf"
                        )
                    )
                parent_mappings.append(
                    {
                        "vulnerable": pkg,
                        "chosen_parent": chosen,
                        "alternatives": alternatives,
                        "explanation": explanation,
                    }
                )

        if mapping_log:
            notice("Parent target mapping: " + "; ".join(mapping_log))

        packages = sorted(target_set)
        update_attempted = False
        if not packages:
            # T011 safeguard: actionable warning, zero‑exit behavior
            msg = (
                "No explicit parent targets computed; skipping batch composer update. "
                "Adjust root requirements or set SENTINEL_PARENT_REMEDIATION=off to fall back to leaf updates."
            )
            warning(msg)
            warnings_list.append(msg)
        else:
            notice("Attempting composer update for " + ", ".join(packages))
            update_cmd = [
                "composer",
                "update",
                "--with-all-dependencies",
                "--no-install",
                "--no-interaction",
                "--no-progress",
                "--no-scripts",
                "--no-plugins",
                *packages,
            ]
            update_proc = run_composer_guarded(
                update_cmd, [arg for arg in update_cmd if arg != "--with-all-dependencies"]
            )
            update_attempted = True
            if update_proc.returncode != 0:
                warning(
                    f"composer update failed (exit {update_proc.returncode}): {update_proc.stderr.strip()[:240]}"
                )
                for package, entry in vulnerabilities.items():
                    skip_advisories(
                        package,
                        entry,
                        "update-failed",
                        update_proc.stderr.strip()[:240],
                    )
            else:
                if update_proc.stdout:
                    notice(
                        "composer update output: "
                        + update_proc.stdout.strip().splitlines()[0][:240]
                    )
                notice("composer update completed successfully")
    elif not vulnerabilities and initial_audit is not None:
        notice("Skipping composer update because no advisories were detected")

    versions_after = load_lock_versions(composer_lock)
    if vulnerabilities:
        unchanged = [
            pkg
            for pkg in vulnerabilities
            if versions_after.get(pkg) == versions_before.get(pkg)
        ]
        if unchanged:
            notice(
                "Packages with unchanged versions after update attempt: "
                + ", ".join(sorted(unchanged))
            )

    def collect_remaining() -> Optional[Dict[str, Dict[str, Any]]]:
        # Advisories skipped by policy filters are reported as exclusions, not as unresolved.
        results = collect_audit_results("Post-remediation")
        if results is None:
            return None
        return {
            package: entry
            for package, entry in results.items()
            if package not in policy_skipped_packages
        }

    final_audit = collect_remaining() if initial_audit is not None else None
    remaining: Dict[str, Dict[str, Any]] = final_audit or {}

    if vulnerabilities and final_audit is not None:
        unresolved_packages = {
            package: vulnerabilities[package]
            for package in vulnerabilities
            if package in remaining
            and not any(item.get("package") == package for item in skipped)
        }
        if (
            unresolved_packages
            and locals().get("update_attempted", False)
            and policy_strategy != "require"
        ):
            notice(
                "mode.strategy 'update' leaves composer.json constraints untouched; "
                "skipping composer require fallback for: "
                + ", ".join(sorted(unresolved_packages.keys()))
            )
        elif unresolved_packages and locals().get("update_attempted", False):
            notice(
                "Initial update left unresolved advisories: "
                + ", ".join(sorted(unresolved_packages.keys()))
            )
            for package, advisory in unresolved_packages.items():
                current_version = versions_after.get(package) or versions_before.get(package)
                # Only advisories still reported drive the fallback.
                updated = attempt_require_adjustment(
                    package, remaining.get(package) or advisory, current_version
                )
                if updated:
                    notice(
                        f"Adjusted requirement for {package}; new target version {updated}"
                    )
            versions_after = load_lock_versions(composer_lock)
            final_audit = collect_remaining()
            remaining = final_audit or {}

    verification_ok = initial_audit is not None and final_audit is not None
    if not composer_json.exists():
        verification_status = sentinel_verification.STATUS_SKIPPED
    elif verification_ok:
        verification_status = sentinel_verification.STATUS_PASSED
    else:
        verification_status = sentinel_verification.STATUS_FAILED
        # Unverified changes are discarded: nothing is committed, pushed or
        # reported as resolved, and every advisory known from the initial
        # audit stays open.
        restore_composer_files(pre_remediation_snapshot)
        versions_after = load_lock_versions(composer_lock)
        remaining = {
            package: entry
            for package, entry in initial_vulnerabilities.items()
            if package not in policy_skipped_packages
        }
        warning(
            "Composer audit verification failed; remediation changes were discarded and "
            "known advisories remain unresolved"
        )

    if verification_ok and remaining:
        warning(
            "Composer audit still reports advisories for: "
            + ", ".join(sorted(remaining.keys()))
        )
    elif verification_ok:
        notice("Composer audit reports no remaining advisories after remediation")

    def remaining_ids(package: str) -> Set[str]:
        return {
            str(item.get("advisory_id") or "")
            for item in package_advisories(remaining.get(package) or {})
        }

    for package, entry in initial_vulnerabilities.items():
        still_open = remaining_ids(package) if package in remaining else set()
        fixed_items = [
            item
            for item in package_advisories(entry)
            if str(item.get("advisory_id") or "") not in still_open
            and (package, str(item.get("advisory_id") or "")) not in skipped_advisory_keys
        ]
        initial_version = versions_before.get(package, "")
        updated_version = versions_after.get(package, "")
        for item in fixed_items:
            resolved.append(
                {
                    "package": package,
                    "current_version": initial_version,
                    "target_version": updated_version,
                    **advisory_report_fields(item),
                    "notes": item.get("title"),
                }
            )

    # Ensure deterministic ordering before reporting
    sort_resolved_entries(resolved)
    if resolved:
        notice(
            "Resolved advisories: "
            + ", ".join(
                f"{item['package']} -> {item['target_version']}" for item in resolved
            )
        )
    else:
        notice("No advisories resolved in this run")

    sort_skipped_entries(skipped)
    if skipped:
        warning(
            "Skipped advisories: "
            + ", ".join(
                f"{item['package']} ({item['reason']})" for item in skipped
            )
        )

    # Advisories still reported after remediation. Those with a known
    # severity are "unresolved"; only advisories whose severity could not be
    # determined are "unknown" and escalated as such.
    unresolved: List[Dict] = []
    unknown: List[Dict] = []
    for package, entry in remaining.items():
        for item in package_advisories(entry):
            fields = advisory_report_fields(item)
            if (package, fields["advisory_id"]) in skipped_advisory_keys:
                continue
            record = {
                "package": package,
                "current_version": versions_after.get(package, ""),
                **fields,
                "recommended_fix": item.get("recommended") or "manual",
                "notes": item.get("title") or "Needs review",
            }
            if fields["severity"] == "unknown":
                unknown.append(record)
            else:
                unresolved.append(record)

    sort_unknown_entries(unresolved)
    sort_unknown_entries(unknown)

    pr_number = None
    pr_url = None
    pr_status = "unchanged"

    preferred_push_token = git_actor_token_value or os.environ.get("GITHUB_TOKEN")
    _mask_secret(preferred_push_token)
    if not preferred_push_token:
        warning(
            "No authentication token available for git pushes; durable PR may not be updated"
        )

    actor_token_available = bool(git_actor_token_value)

    durable_title: Optional[str] = None
    if existing_pr_data:
        pr_number = existing_pr_data.get("number")
        pr_url = existing_pr_data.get("html_url")
        durable_title = existing_pr_data.get("title") or None

    pushed = False
    if resolved and sync_status not in {"conflict", "detached"}:
        diff = run(["git", "status", "--porcelain"], cwd=workspace, capture_output=True)
        status_output = diff.stdout.strip()
        notice(
            "git status --porcelain output: " + (status_output or "clean")
        )
        if status_output:
            configure_git_identity(workspace)
            run(["git", "add", "composer.json", "composer.lock"], cwd=workspace)
            commit_lines = [SENTINEL_COMMIT_SUBJECT, ""] + [
                f"- {item.get('package')} -> {item.get('target_version')} ({item.get('advisory_id')})"
                for item in resolved
            ]
            run(["git", "commit", "-m", "\n".join(commit_lines)], cwd=workspace, check=True)
            # Merge with entries already listed on the open PR unless the
            # branch was rebuilt from base (old entries may be stale then).
            title_seed = durable_title if sync_status != "rebuilt" else None
            expected_title = policy_pr_settings["title"] or build_durable_title(title_seed, resolved)
            if preferred_push_token:
                pushed = push_branch(
                    workspace,
                    repo,
                    branch_name,
                    preferred_push_token,
                    expected_sha=remote_branch_sha,
                )
                if pushed:
                    client = GitHubClient(
                        token=preferred_push_token,
                        api_url=os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                    )
                    try:
                        pr = ensure_pr(
                            client,
                            repo,
                            owner,
                            branch_name,
                            durable_base_branch,
                            title=expected_title,
                            body=None,
                            labels=policy_pr_settings["labels"],
                            draft=policy_pr_settings["draft"],
                        )
                        pr_number = pr.get("number") if pr else None
                        pr_url = pr.get("html_url") if pr else None
                        if pr_number and pr.get("title") != expected_title:
                            client.request(
                                "PATCH",
                                f"/repos/{repo}/pulls/{pr_number}",
                                data={"title": expected_title},
                            )
                        durable_title = expected_title
                    except GitHubError as exc:  # type: ignore[name-defined]
                        warning(f"Failed to create or update durable PR (status {exc.status})")
                    pr_status = "updated"
                else:
                    pr_status = "push-failed"
            else:
                warning("Authentication token missing; unable to push durable branch")
                durable_title = expected_title
                pr_status = "updated"
        else:
            notice("No file changes detected; skipping commit and push")

    # A rebase onto a moved base (or a rebuild from base after a failed
    # rebase) changes the tip without file changes; push it so the open PR
    # neither falls behind the base nor keeps a conflicting tip.
    # An unverified tip is never pushed.
    local_head = ""
    if (workspace / ".git").exists():
        local_head = run(["git", "rev-parse", "HEAD"], cwd=workspace, capture_output=True).stdout.strip()
    if (
        not pushed
        and verification_ok
        and pr_status != "push-failed"
        and sync_status in {"clean", "rebuilt"}
        and (existing_pr_data or not pr_lookup_ok)
        and remote_branch_sha
        and preferred_push_token
    ):
        head_sha = local_head
        if head_sha and head_sha != remote_branch_sha:
            action = "rebuilt from" if sync_status == "rebuilt" else "rebased onto"
            notice(f"Durable branch '{branch_name}' was {action} {durable_base_branch}; pushing it")
            pushed = push_branch(
                workspace,
                repo,
                branch_name,
                preferred_push_token,
                expected_sha=remote_branch_sha,
            )
            pr_status = "rebased" if pushed else "push-failed"

    # Retire legacy branches once the stable branch carries the remediation,
    # or when there is nothing left to remediate.
    retire: List[str] = list(branches_to_delete)
    if pushed or (
        verification_ok
        and not resolved
        and not remaining
        and sync_status not in {"conflict", "detached"}
    ):
        retire.extend(renamed_legacy_branches)
    if retire and (workspace / ".git").exists() and pr_status != "push-failed":
        if preferred_push_token:
            delete_remote_branches(
                workspace, retire, branch_name, preferred_push_token, legacy_branch_shas
            )
        else:
            warning(
                "Authentication token missing; unable to retire legacy durable branch(es)"
            )

    if verification_status == sentinel_verification.STATUS_FAILED:
        warnings_list.extend(verification_errors)
        if pr_status == "unchanged":
            pr_status = "verification-failed"

    # Record the result on the durable PR so the separate automerge run only
    # merges a head SHA that this audit actually verified. Until this record
    # is confirmed the pending record written before the audit stays in place.
    verification_info: Dict[str, Any] = {
        "status": verification_status,
        "errors": list(verification_errors),
        "head_sha": None,
        "recorded": False,
        "merge_blocked": False,
    }
    remote_tip = local_head if pushed else remote_branch_sha
    if pr_number and preferred_push_token and remote_tip:
        record = verification_status != sentinel_verification.STATUS_PASSED or remote_tip == local_head
        if record:
            verification_info["head_sha"] = remote_tip
            verification_info["recorded"] = record_verification(
                GitHubClient(
                    token=preferred_push_token,
                    api_url=os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                ),
                repo,
                int(pr_number),
                verification_status,
                remote_tip,
                os.environ.get("GITHUB_RUN_ID", "0"),
            )
        else:
            notice(
                f"Durable branch tip {remote_tip[:12]} differs from the audited commit; "
                "leaving the pending verification record in place"
            )
    # With a token, an open durable PR now carries this run's confirmed
    # record, the pending record written before the audit, or (when created
    # by this run) no record at all; only a confirmed "passed" unblocks it.
    verification_info["merge_blocked"] = bool(pr_number and preferred_push_token) and not (
        verification_status == sentinel_verification.STATUS_PASSED and verification_info["recorded"]
    )
    if verification_status == sentinel_verification.STATUS_FAILED:
        message = "Composer audit verification failed: no remediation was committed"
        if verification_info["recorded"]:
            message += f"; automerge of durable PR #{pr_number} stays blocked until a later run verifies it."
        elif verification_info["merge_blocked"]:
            message += (
                f"; the failure could not be recorded on durable PR #{pr_number}, but its pending "
                "record keeps automerge blocked until a later run verifies it."
            )
        else:
            message += "."
        warnings_list.append(message)
    elif verification_status == sentinel_verification.STATUS_PASSED and verification_info["merge_blocked"]:
        warnings_list.append(
            f"Audit verification passed but was not recorded on durable PR #{pr_number}; "
            "automerge stays blocked until a later run records it."
        )

    return Outcome(
        resolved=resolved,
        skipped=skipped,
        unknown=unknown,
        unresolved=unresolved,
        parent_mappings=parent_mappings,
        warnings=warnings_list + excluded_guard_warnings,
        branch=branch_name,
        pr_base=durable_base_branch,
        pr_title=durable_title,
        pr_number=pr_number,
        pr_url=pr_url,
        pr_status=pr_status,
        sync_status=sync_status,
        composer_version=composer_version,
        runtime=runtime_info,
        production_branch=production_branch,
        production_workflow_sync=workflow_sync_policy,
        git_actor=git_actor_username,
        git_actor_token_secret=git_actor_token_secret,
        git_actor_token_present=actor_token_available,
        allow_auto_merge=allow_auto_merge_policy,
        force_auto_merge=force_auto_merge_policy,
        extras=build_extras(),
        verification=verification_info,
    )


def _coerce_bool(value: Optional[str]) -> Optional[bool]:
    if value is None:
        return None
    candidate = value.strip().lower()
    if candidate in {"1", "true", "yes", "on"}:
        return True
    if candidate in {"0", "false", "no", "off"}:
        return False
    return None


def _load_json_env(name: str) -> Optional[Dict[str, Any]]:
    raw_value = os.environ.get(name)
    if not raw_value or not raw_value.strip():
        return None
    try:
        loaded = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        warning(f"Failed to parse {name}: {exc}")
        return None
    if isinstance(loaded, dict):
        return loaded
    warning(f"Expected {name} to decode to an object; received {type(loaded).__name__}.")
    return None


def _build_ai_patch_payload(workspace: Path) -> Optional[Dict[str, Any]]:
    sessions: List[Dict[str, Any]] = []

    sessions_env = os.environ.get("SENTINEL_AI_SESSIONS")
    if sessions_env and sessions_env.strip():
        try:
            raw_sessions = json.loads(sessions_env)
        except json.JSONDecodeError as exc:
            warning(f"Failed to parse SENTINEL_AI_SESSIONS: {exc}")
            raw_sessions = []
        if isinstance(raw_sessions, list):
            for idx, raw_config in enumerate(raw_sessions):
                if not isinstance(raw_config, dict):
                    warning(f"Ignoring AI session #{idx} because configuration is not an object")
                    continue
                composer_command = raw_config.get("composer_command")
                if not isinstance(composer_command, str) or not composer_command.strip():
                    warning(f"AI session #{idx} missing composer_command; skipping")
                    continue
                session: Dict[str, Any] = {"composer_command": composer_command.strip()}
                for key in (
                    "workspace",
                    "failure_log_path",
                    "failure_snippet",
                    "failure_signature",
                    "policy_context_file",
                    "dry_run_response",
                    "openai_model",
                    "openai_organization",
                    "openai_base_url",
                ):
                    value = raw_config.get(key)
                    if isinstance(value, str) and value.strip():
                        session[key] = value.strip()
                policy_context_value = raw_config.get("policy_context")
                if isinstance(policy_context_value, dict):
                    session["policy_context"] = policy_context_value
                allow_major_value = raw_config.get("allow_major")
                if isinstance(allow_major_value, bool):
                    session["allow_major"] = allow_major_value
                sessions.append(session)
        elif sessions_env.strip():
            warning("SENTINEL_AI_SESSIONS did not contain a JSON array; ignoring custom sessions")

    if not sessions:
        composer_command_env = os.environ.get("SENTINEL_AI_FAILURE_COMMAND")
        if composer_command_env and composer_command_env.strip():
            session: Dict[str, Any] = {"composer_command": composer_command_env.strip()}

            workspace_override = os.environ.get("SENTINEL_AI_WORKSPACE")
            if workspace_override and workspace_override.strip():
                session["workspace"] = workspace_override.strip()

            failure_log_env = os.environ.get("SENTINEL_AI_FAILURE_LOG_PATH")
            if failure_log_env and failure_log_env.strip():
                session["failure_log_path"] = failure_log_env.strip()

            failure_snippet_env = os.environ.get("SENTINEL_AI_FAILURE_SNIPPET")
            if failure_snippet_env and failure_snippet_env.strip():
                session["failure_snippet"] = failure_snippet_env.strip()

            failure_sig_env = os.environ.get("SENTINEL_AI_FAILURE_SIGNATURE")
            if failure_sig_env and failure_sig_env.strip():
                session["failure_signature"] = failure_sig_env.strip()

            policy_context = _load_json_env("SENTINEL_AI_POLICY_CONTEXT")
            if policy_context:
                session["policy_context"] = policy_context

            policy_context_file_env = os.environ.get("SENTINEL_AI_POLICY_CONTEXT_FILE")
            if policy_context_file_env and policy_context_file_env.strip():
                session["policy_context_file"] = policy_context_file_env.strip()

            allow_major_env = _coerce_bool(os.environ.get("SENTINEL_AI_ALLOW_MAJOR"))
            if allow_major_env is not None:
                session["allow_major"] = allow_major_env

            openai_model_env = (
                os.environ.get("SENTINEL_AI_OPENAI_MODEL")
                or os.environ.get("INPUT_OPENAI_MODEL")
            )
            if openai_model_env and openai_model_env.strip():
                session["openai_model"] = openai_model_env.strip()

            openai_org_env = (
                os.environ.get("SENTINEL_AI_OPENAI_ORGANIZATION")
                or os.environ.get("INPUT_OPENAI_ORGANIZATION")
            )
            if openai_org_env and openai_org_env.strip():
                session["openai_organization"] = openai_org_env.strip()

            openai_base_env = (
                os.environ.get("SENTINEL_AI_OPENAI_BASE_URL")
                or os.environ.get("INPUT_OPENAI_BASE_URL")
            )
            if openai_base_env and openai_base_env.strip():
                session["openai_base_url"] = openai_base_env.strip()

            dry_run_env = os.environ.get("SENTINEL_AI_DRY_RUN_RESPONSE")
            if dry_run_env and dry_run_env.strip():
                session["dry_run_response"] = dry_run_env.strip()

            sessions.append(session)

    if not sessions:
        return None

    payload: Dict[str, Any] = {"sessions": sessions}

    log_hint = os.environ.get("SENTINEL_AI_LOG_PATH")
    if log_hint and log_hint.strip():
        payload["log_hint"] = log_hint.strip()

    summary_hint = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_hint and summary_hint.strip():
        payload["summary_path"] = summary_hint.strip()

    # Ensure each session defaults to the current workspace when unspecified.
    for session in payload["sessions"]:
        if "workspace" not in session:
            session["workspace"] = str(workspace)

    return payload


outcome = perform_run()

workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
raw_policy_input = (
    os.environ.get("INPUT_POLICY_PATH")
    or os.environ.get("INPUT_POLICY-PATH")
    or ""
)
default_policy_candidate = (workspace / DEFAULT_POLICY_PATH).resolve()
legacy_policy_candidate = (workspace / LEGACY_POLICY_PATH).resolve()
if raw_policy_input:
    policy_input = raw_policy_input
elif default_policy_candidate.exists():
    policy_input = DEFAULT_POLICY_PATH
elif legacy_policy_candidate.exists():
    policy_input = LEGACY_POLICY_PATH
else:
    policy_input = DEFAULT_POLICY_PATH
policy_path = (workspace / policy_input).resolve()
policy_hash = hashlib.sha256(policy_path.read_bytes()).hexdigest() if policy_path.exists() else ""

# Determine parent remediation toggle mode (T001)
parent_mode_raw = (os.environ.get("SENTINEL_PARENT_REMEDIATION") or "auto").strip().lower()
if parent_mode_raw in {"off", "disabled", "0", "false", "no"}:
    parent_mode = "off"
else:
    # Treat any other value (including empty/on/true/auto) as auto-enabled
    parent_mode = "auto"

payload = {
    "repo": os.environ.get("GITHUB_REPOSITORY", "unknown/repo"),
    "run_id": os.environ.get("GITHUB_RUN_ID", "0"),
    "timestamp": datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat(),
    "production_branch": outcome.production_branch,
    "production_workflow_sync": outcome.production_workflow_sync,
    "pr_base": outcome.pr_base,
    "policy_path": str(policy_path),
    "policy_hash": policy_hash,
    "composer_version": outcome.composer_version,
    "composer_audit": {
        "advisories": outcome.resolved,
        "skipped": outcome.skipped,
        "unresolved": outcome.unresolved,
        "unknown": outcome.unknown,
    },
    "runtime": outcome.runtime,
    "sync": {"status": outcome.sync_status},
    "git_actor": {
        "username": outcome.git_actor,
        "token_secret": outcome.git_actor_token_secret,
        "token_present": outcome.git_actor_token_present,
    },
    "merge_policy": {
        "allow_auto_merge": outcome.allow_auto_merge,
        "force": outcome.force_auto_merge,
    },
    # T012: Parent mapping rationale for renderers/contracts
    "parent_mappings": outcome.parent_mappings,
    # Propagate any actionable warnings captured during remediation
    "warnings": outcome.warnings,
    # Audit verification: passed | failed | skipped, with the recorded head SHA.
    "verification": outcome.verification,
    # Feature toggle: parent remediation mode ('auto' by default, 'off' to disable)
    "parent_remediation_mode": parent_mode,
    "durable_pr": {
        "branch": outcome.branch,
        "base": outcome.pr_base,
        "number": outcome.pr_number,
        "url": outcome.pr_url,
        "status": outcome.pr_status,
        "title": outcome.pr_title,
    },
}
# Policy-derived fields: renovate_guard_mode, renovate_signals, pr_settings, abandoned.
payload.update(outcome.extras)

ai_patch_payload = _build_ai_patch_payload(workspace)
if ai_patch_payload:
    payload["ai_patch_recovery"] = ai_patch_payload

output_path = Path(os.environ.get("SENTINEL_REQUEST_PATH"))
output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

create_automerge_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(os.environ.get("COMPOSER_SENTINEL_ROOT", Path.cwd()))
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))
from security import is_allowed_token_env as _is_allowed_token_env, validate_repo as _validate_repo  # type: ignore
from yaml_util import minimal_yaml_load  # type: ignore

DEFAULT_ACTOR_TOKEN_SECRET = "COMPOSER_SENTINEL_TOKEN"
DEFAULT_BRANCH_PREFIX = "deps/"
DEFAULT_BRANCH_COMPONENT = "composer-sentinel"
DEFAULT_PRODUCTION_BRANCH = "main"
DEFAULT_POLICY_PATH = ".github/composer-sentinel-settings.yml"
LEGACY_POLICY_PATH = ".github/composer-sentinel.yml"


def load_policy(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
        return {}
    except ModuleNotFoundError:
        return minimal_yaml_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover
        print(
            f"::warning::Failed to parse policy file for automerge request: {exc}",
            file=sys.stderr,
        )
        try:
            return minimal_yaml_load(path.read_text(encoding="utf-8"))
        except Exception:
            return {}


def extract_pr_base(data: Dict[str, Any]) -> Optional[str]:
    pr_section = data.get("pr") if isinstance(data, dict) else None
    if isinstance(pr_section, dict):
        base = pr_section.get("base")
        if isinstance(base, str) and base.strip():
            return base.strip()
    return None


def extract_production_branch(data: Dict[str, Any]) -> Optional[str]:
    production_section = data.get("production") if isinstance(data, dict) else None
    if isinstance(production_section, dict):
        branch = production_section.get("branch")
        if isinstance(branch, str) and branch.strip():
            return branch.strip()
    return None


def extract_branch_prefix(data: Dict[str, Any]) -> Optional[str]:
    pr_section = data.get("pr") if isinstance(data, dict) else None
    if isinstance(pr_section, dict):
        prefix = pr_section.get("branch_prefix")
        if isinstance(prefix, str) and prefix.strip():
            return prefix.strip()
    return None


def extract_merge_method(data: Dict[str, Any]) -> Optional[str]:
    merge_policy = data.get("merge_policy") if isinstance(data, dict) else None
    if isinstance(merge_policy, dict):
        method = merge_policy.get("merge_method")
        if isinstance(method, str) and method.strip():
            return method.strip()
    return None


def parse_required_checks(raw_value: Optional[str]) -> List[str]:
    if not raw_value:
        return []
    checks: List[str] = []
    for chunk in raw_value.replace("\n", ",").split(","):
        candidate = chunk.strip()
        if candidate and candidate not in checks:
            checks.append(candidate)
    return checks


def sanitize_branch_component(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", value)


output_path = Path(os.environ.get("AUTOMERGE_REQUEST_PATH"))
repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
_validate_repo(repo)
run_id = os.environ.get("GITHUB_RUN_ID", "0")

workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
raw_policy_input = (
    os.environ.get("INPUT_POLICY_PATH")
    or os.environ.get("INPUT_POLICY-PATH")
    or ""
)
default_policy_candidate = (workspace / DEFAULT_POLICY_PATH).resolve()
legacy_policy_candidate = (workspace / LEGACY_POLICY_PATH).resolve()
if raw_policy_input:
    policy_input = raw_policy_input
elif default_policy_candidate.exists():
    policy_input = DEFAULT_POLICY_PATH
elif legacy_policy_candidate.exists():
    policy_input = LEGACY_POLICY_PATH
else:
    policy_input = DEFAULT_POLICY_PATH
policy_path = (workspace / policy_input).resolve()
policy_data = load_policy(policy_path)

repo_name = repo.split("/")[-1] if repo and "/" in repo else repo

merge_policy_block = policy_data.get("merge_policy") if isinstance(policy_data, dict) else None
allow_auto_merge_policy = False
force_auto_merge_policy = False
merge_method_policy = None
if isinstance(merge_policy_block, dict):
    allow_val = merge_policy_block.get("allow_auto_merge")
    force_val = merge_policy_block.get("force")
    if isinstance(allow_val, bool):
        allow_auto_merge_policy = allow_val
    if isinstance(force_val, bool):
        force_auto_merge_policy = force_val
    merge_method_policy = extract_merge_method(policy_data)

input_merge_method = (
    os.environ.get("INPUT_MERGE_METHOD")
    or os.environ.get("INPUT_MERGE-METHOD")
    or ""
).strip()
merge_method = input_merge_method or (merge_method_policy or "merge")
if merge_method.lower() not in {"merge", "squash", "rebase"}:
    merge_method = "merge"

input_branch_override = (
    os.environ.get("INPUT_PRODUCTION_BRANCH")
    or os.environ.get("INPUT_PRODUCTION-BRANCH")
    or ""
).strip()
policy_pr_base = extract_pr_base(policy_data)
policy_production_branch = extract_production_branch(policy_data)

if input_branch_override and (
    not policy_production_branch
    or input_branch_override.lower() != DEFAULT_PRODUCTION_BRANCH.lower()
):
    production_branch = input_branch_override
elif policy_production_branch:
    production_branch = policy_production_branch
else:
    production_branch = DEFAULT_PRODUCTION_BRANCH

pr_base = policy_pr_base or production_branch

merge_strategy = (
    os.environ.get("INPUT_MERGE_STRATEGY")
    or os.environ.get("INPUT_MERGE-STRATEGY")
    or "merge"
).strip().lower()
if merge_strategy not in {"merge", "ff-only"}:
    merge_strategy = "merge"

branch_prefix = extract_branch_prefix(policy_data) or DEFAULT_BRANCH_PREFIX
main_branch_component = sanitize_branch_component(DEFAULT_BRANCH_COMPONENT)
branch_name = f"{branch_prefix}{main_branch_component}"
branch_candidates: List[str] = [branch_name]
if repo_name:
    repo_component = sanitize_branch_component(repo_name)
    legacy_candidate = f"{branch_prefix}{repo_component}"
    if legacy_candidate not in branch_candidates:
        branch_candidates.append(legacy_candidate)

required_checks_raw = (
    os.environ.get("INPUT_REQUIRED_CHECKS")
    or os.environ.get("INPUT_REQUIRED-CHECKS")
)
required_checks = parse_required_checks(required_checks_raw)

allow_auto_merge = allow_auto_merge_policy
force_auto_merge = force_auto_merge_policy

git_actor_username: Optional[str] = None
git_actor_token_secret: Optional[str] = None
if isinstance(policy_data, dict):
    git_block = policy_data.get("git")
    if isinstance(git_block, dict):
        actor_block = git_block.get("actor")
        if isinstance(actor_block, dict):
            username_val = actor_block.get("username")
            token_secret_val = actor_block.get("token_secret")
            if isinstance(username_val, str) and username_val.strip():
                git_actor_username = username_val.strip()
            if isinstance(token_secret_val, str) and token_secret_val.strip():
                candidate_name = token_secret_val.strip()
                if _is_allowed_token_env(candidate_name):
                    git_actor_token_secret = candidate_name
                else:
                    print(f"::warning::token_secret '{candidate_name}' is not in the allowed pattern; ignoring", file=sys.stderr)

if git_actor_username and not git_actor_token_secret:
    git_actor_token_secret = DEFAULT_ACTOR_TOKEN_SECRET

# GitHub login that must author the durable PR. Empty means "the user the
# automerge token authenticates as" (resolved at merge time).
sentinel_actor = (
    os.environ.get("INPUT_SENTINEL_ACTOR")
    or os.environ.get("INPUT_SENTINEL-ACTOR")
    or ""
).strip()
if not sentinel_actor and isinstance(merge_policy_block, dict):
    policy_actor = merge_policy_block.get("sentinel_actor")
    if isinstance(policy_actor, str) and policy_actor.strip():
        sentinel_actor = policy_actor.strip()

payload: Dict[str, Any] = {
    "repo": repo,
    "run_id": run_id,
    "policy_path": str(policy_path),
    "pr_number": 0,
    "sentinel_actor": sentinel_actor or None,
    "branch_prefix": branch_prefix,
    "branch_name": branch_name,
    "branch_candidates": branch_candidates,
    "production_branch": production_branch,
    "pr_base": pr_base,
    "merge_method": merge_method.lower(),
    # Required checks are evaluated live on the PR head by the automerge run;
    # the request carries no precomputed check result.
    "required_checks": required_checks,
    "allow_merge": allow_auto_merge,
    "force_merge": force_auto_merge,
    "git_actor": {
        "username": git_actor_username,
        "token_secret": git_actor_token_secret,
    },
}

output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

create_sync_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

ROOT_DIR = Path(os.environ.get("COMPOSER_SENTINEL_ROOT", Path.cwd()))
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))
from security import is_allowed_token_env as _is_allowed_token_env, validate_repo as _validate_repo  # type: ignore
from yaml_util import minimal_yaml_load  # type: ignore

DEFAULT_PRODUCTION_BRANCH = "main"
DEFAULT_ACTOR_TOKEN_SECRET = "COMPOSER_SENTINEL_TOKEN"
DEFAULT_POLICY_PATH = ".github/composer-sentinel-settings.yml"
LEGACY_POLICY_PATH = ".github/composer-sentinel.yml"


def load_policy(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
        return {}
    except ModuleNotFoundError:
        return minimal_yaml_load(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def extract_pr_base(data: Dict[str, Any]) -> Optional[str]:
    pr_section = data.get("pr") if isinstance(data, dict) else None
    if isinstance(pr_section, dict):
        base = pr_section.get("base")
        if isinstance(base, str) and base.strip():
            return base.strip()
    return None


def extract_production_branch(data: Dict[str, Any]) -> Optional[str]:
    production_section = data.get("production") if isinstance(data, dict) else None
    if isinstance(production_section, dict):
        branch = production_section.get("branch")
        if isinstance(branch, str) and branch.strip():
            return branch.strip()
    return None


repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
_validate_repo(repo)
run_id = os.environ.get("GITHUB_RUN_ID", "0")

workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
raw_policy_input = (
    os.environ.get("INPUT_POLICY_PATH")
    or os.environ.get("INPUT_POLICY-PATH")
    or ""
)
default_policy_candidate = (workspace / DEFAULT_POLICY_PATH).resolve()
legacy_policy_candidate = (workspace / LEGACY_POLICY_PATH).resolve()
if raw_policy_input:
    policy_input = raw_policy_input
elif default_policy_candidate.exists():
    policy_input = DEFAULT_POLICY_PATH
elif legacy_policy_candidate.exists():
    policy_input = LEGACY_POLICY_PATH
else:
    policy_input = DEFAULT_POLICY_PATH
policy_path = (workspace / policy_input).resolve()
policy_data = load_policy(policy_path)

input_branch_override = (
    os.environ.get("INPUT_PRODUCTION_BRANCH")
    or os.environ.get("INPUT_PRODUCTION-BRANCH")
    or ""
).strip()
policy_pr_base = extract_pr_base(policy_data)
policy_production_branch = extract_production_branch(policy_data)

if input_branch_override and (
    not policy_production_branch
    or input_branch_override.lower() != DEFAULT_PRODUCTION_BRANCH.lower()
):
    production_branch = input_branch_override
elif policy_production_branch:
    production_branch = policy_production_branch
else:
    production_branch = DEFAULT_PRODUCTION_BRANCH

pr_base = policy_pr_base or production_branch

merge_strategy = (
    os.environ.get("INPUT_MERGE_STRATEGY")
    or os.environ.get("INPUT_MERGE-STRATEGY")
    or "merge"
).strip().lower()
if merge_strategy not in {"merge", "ff-only"}:
    merge_strategy = "merge"

git_actor_username: Optional[str] = None
git_actor_token_secret: Optional[str] = None
if isinstance(policy_data, dict):
    git_block = policy_data.get("git")
    if isinstance(git_block, dict):
        actor_block = git_block.get("actor")
        if isinstance(actor_block, dict):
            username_val = actor_block.get("username")
            token_secret_val = actor_block.get("token_secret")
            if isinstance(username_val, str) and username_val.strip():
                git_actor_username = username_val.strip()
            if isinstance(token_secret_val, str) and token_secret_val.strip():
                candidate_name = token_secret_val.strip()
                if _is_allowed_token_env(candidate_name):
                    git_actor_token_secret = candidate_name
                else:
                    print(f"::warning::token_secret '{candidate_name}' is not in the allowed pattern; ignoring", file=sys.stderr)

if git_actor_username and not git_actor_token_secret:
    git_actor_token_secret = DEFAULT_ACTOR_TOKEN_SECRET

payload: Dict[str, Any] = {
    "repo": repo,
    "run_id": run_id,
    "policy_path": str(policy_path),
    "production_branch": production_branch,
    "pr_base": pr_base,
    "merge_strategy": merge_strategy,
    "git_actor": {
        "username": git_actor_username,
        "token_secret": git_actor_token_secret or DEFAULT_ACTOR_TOKEN_SECRET,
    },
}

output_path = Path(os.environ.get("SYNC_REQUEST_PATH"))
output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

# Validate the consumer policy against schemas/policy.schema.json before doing
# any work. Mode comes from the `policy-validation` input or
# SENTINEL_POLICY_VALIDATION (default `warn`):
#   warn  - one ::warning:: per problem; the run continues with runtime defaults.
#   error - one ::error:: per problem; the run stops with exit 78.
validate_policy() {
  local validator="${COMPOSER_SENTINEL_ROOT}/src/validate_policy.py"
  local schema="${COMPOSER_SENTINEL_ROOT}/schemas/policy.schema.json"
  if [[ ! -f "${validator}" || ! -f "${schema}" ]]; then
    echo "::error::Policy validator or schema missing (${validator}, ${schema})" >&2
    exit 70
  fi
  if ! python3 "${validator}" --from-env --schema "${schema}" >&2; then
    echo "::error::Composer Sentinel policy is invalid; fix the errors above and rerun." >&2
    exit 78
  fi
}

main() {
  if [[ $# -lt 1 ]]; then
    echo "::error::Missing command. Expected 'sentinel', 'automerge', or 'sync'." >&2
    exit 64
  fi

  local command="$1"
  shift || true

  setup_ai_environment

  case "${command}" in
    sentinel|automerge|sync)
      validate_policy
      ;;
  esac

  case "${command}" in
    sentinel)
      if ! has_flag "--request" "$@"; then
        local req
        req="$(mktemp /tmp/sentinel-request.XXXXXX)"
        export SENTINEL_REQUEST_PATH="${req}"
        create_sentinel_request "${req}"
        set -- --request "${req}" "$@"
      fi
      "$(resolve_script "docker_auth")" login || true
      exec "$(resolve_script "sentinel")" "$@"
      ;;
    automerge)
      if ! has_flag "--request" "$@"; then
        local req
        req="$(mktemp /tmp/automerge-request.XXXXXX)"
        export AUTOMERGE_REQUEST_PATH="${req}"
        create_automerge_request "${req}"
        if [[ "${AUTOMERGE_TEST_MODE:-0}" == "1" ]]; then
          install -m 600 "${req}" /tmp/automerge-request.json
        fi
        set -- --request "${req}" "$@"
      fi
      "$(resolve_script "docker_auth")" login || true
      exec "$(resolve_script "automerge")" "$@"
      ;;
    sync)
      if ! has_flag "--request" "$@"; then
        local req
        req="$(mktemp /tmp/sync-request.XXXXXX)"
        export SYNC_REQUEST_PATH="${req}"
        create_sync_request "${req}"
        set -- --request "${req}" "$@"
      fi
      "$(resolve_script "docker_auth")" login || true
      exec "$(resolve_script "sync")" "$@"
      ;;
    *)
      echo "::error::Unknown command '${command}'. Supported commands: sentinel, automerge, sync." >&2
      exit 64
      ;;
  esac
}

main "$@"
