#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
HOST_SRC_DIR="${SCRIPT_DIR}/src"
CONTAINER_SRC_DIR="/workspace/src"
if [[ -d "${CONTAINER_SRC_DIR}" ]]; then
  export COMPOSER_SENTINEL_ROOT="$( cd "${CONTAINER_SRC_DIR}/.." && pwd )"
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

create_sentinel_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(os.environ.get("COMPOSER_SENTINEL_ROOT", Path.cwd()))
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))

DEFAULT_PRODUCTION_BRANCH = "main"
DEFAULT_BRANCH_PREFIX = "security/"

from render_pr import GitHubClient  # type: ignore


def notice(message: str) -> None:
    print(f"::notice::{message}", file=sys.stderr, flush=True)


def warning(message: str) -> None:
    print(f"::warning::{message}", file=sys.stderr, flush=True)


def run(cmd: List[str], *, cwd: Path, check: bool = False, capture_output: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), check=check, capture_output=capture_output, text=True)


def load_lock_versions(lock_path: Path) -> Dict[str, str]:
    versions: Dict[str, str] = {}
    if not lock_path.exists():
        warning("composer.lock not found; version mapping unavailable")
        return versions
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
        for section in ("packages", "packages-dev"):
            for pkg in data.get(section, []) or []:
                name = pkg.get("name")
                version = (pkg.get("version") or "").lstrip("v")
                if name:
                    versions[name] = version
    except json.JSONDecodeError as exc:
        warning(f"Failed to parse composer.lock: {exc}")
    return versions


def parse_audit(raw: str) -> Dict[str, Dict[str, str]]:
    advisories: Dict[str, Dict[str, str]] = {}
    if not raw:
        return advisories
    data = json.loads(raw)
    for package, entries in (data.get("advisories") or {}).items():
        if not entries:
            continue
        entry = entries[0]
        advisories[package] = {
            "advisory_id": entry.get("advisoryId") or entry.get("cve") or "unknown-advisory",
            "severity": (entry.get("severity") or "unknown") or "unknown",
            "title": entry.get("title") or entry.get("link") or "",
            "recommended": entry.get("patchedVersions")
            or entry.get("fixVersion")
            or entry.get("resolvedIn")
            or entry.get("affectedVersions")
            or "",
        }
    return advisories


@dataclass
class Outcome:
    resolved: List[Dict]
    skipped: List[Dict]
    unknown: List[Dict]
    branch: str
    pr_number: Optional[int]
    pr_url: Optional[str]
    pr_status: str
    sync_status: str
    composer_version: Optional[str]
    production_branch: str


def ensure_branch(workspace: Path, branch_name: str, production_branch: str) -> str:
    sync_status = "clean"
    run(["git", "fetch", "origin", production_branch], cwd=workspace, check=True)
    existing = run(["git", "ls-remote", "--heads", "origin", branch_name], cwd=workspace, capture_output=True)
    if existing.stdout.strip():
        run(["git", "fetch", "origin", branch_name], cwd=workspace, check=True)
        run(["git", "checkout", "-B", branch_name, f"origin/{branch_name}"], cwd=workspace, check=True)
        rebased = run(["git", "rebase", f"origin/{production_branch}"], cwd=workspace)
        if rebased.returncode != 0:
            warning("Rebase encountered conflicts; aborting rebase and marking conflict status")
            run(["git", "rebase", "--abort"], cwd=workspace)
            sync_status = "conflict"
    else:
        run(["git", "checkout", "-B", branch_name, f"origin/{production_branch}"], cwd=workspace, check=True)
    return sync_status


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


def push_branch(workspace: Path, repo: str, branch: str, token: str) -> None:
    run(
        [
            "git",
            "remote",
            "set-url",
            "origin",
            f"https://x-access-token:{token}@github.com/{repo}.git",
        ],
        cwd=workspace,
        check=True,
    )
    run([
        "git",
        "push",
        "--force-with-lease",
        "origin",
        branch,
    ], cwd=workspace, check=True)


def ensure_pr(client: GitHubClient, repo: str, owner: str, branch: str, base: str) -> Dict:
    head_ref = f"{owner}:{branch}"
    response = client.request(
        "GET",
        f"/repos/{repo}/pulls",
        params={"head": head_ref, "state": "open"},
    )
    pulls = response.data or []
    if pulls:
        return pulls[0]
    return client.request(
        "POST",
        f"/repos/{repo}/pulls",
        data={
            "title": "chore: composer security updates",
            "head": branch,
            "base": base,
            "body": "Automated Composer Sentinel security updates.",
        },
    ).data or {}


def perform_run() -> Outcome:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
    repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
    owner, repo_name = (repo.split("/", 1) + [""])[:2]

    policy_input = (
        os.environ.get("INPUT_POLICY_PATH")
        or os.environ.get("INPUT_POLICY-PATH")
        or ".github/composer-sentinel.yml"
    )
    policy_path = (workspace / policy_input).resolve()

    policy_data: Dict[str, Any] = {}
    if policy_path.exists():
        try:
            import yaml  # type: ignore

            loaded = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                policy_data = loaded
        except Exception as exc:  # pragma: no cover
            try:
                proc = subprocess.run(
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

    def extract_branch(data: Dict[str, Any]) -> Optional[str]:
        pr_section = data.get("pr") if isinstance(data, dict) else None
        if isinstance(pr_section, dict):
            base = pr_section.get("base")
            if isinstance(base, str) and base.strip():
                return base.strip()
        merge_policy = data.get("merge_policy") if isinstance(data, dict) else None
        if isinstance(merge_policy, dict):
            target = merge_policy.get("target_branch")
            if isinstance(target, str) and target.strip():
                return target.strip()
        return None

    def extract_branch_prefix(data: Dict[str, Any]) -> Optional[str]:
        pr_section = data.get("pr") if isinstance(data, dict) else None
        if isinstance(pr_section, dict):
            prefix = pr_section.get("branch_prefix")
            if isinstance(prefix, str) and prefix.strip():
                return prefix.strip()
        return None

    policy_branch = extract_branch(policy_data)
    if policy_branch:
        notice(
            f"Policy {policy_input} specifies production branch '{policy_branch}'"
        )
    branch_prefix = extract_branch_prefix(policy_data) or DEFAULT_BRANCH_PREFIX
    if branch_prefix:
        notice(f"Using durable branch prefix '{branch_prefix}'")

    input_branch = (
        os.environ.get("INPUT_PRODUCTION_BRANCH")
        or os.environ.get("INPUT_PRODUCTION-BRANCH")
        or ""
    ).strip()
    if input_branch:
        notice(f"Input production branch value '{input_branch}' detected")

    if input_branch and (
        input_branch.lower() != DEFAULT_PRODUCTION_BRANCH.lower()
        or not policy_branch
        or policy_branch.lower() == DEFAULT_PRODUCTION_BRANCH.lower()
    ):
        production_branch = input_branch
    elif policy_branch:
        production_branch = policy_branch
    else:
        production_branch = DEFAULT_PRODUCTION_BRANCH

    branch_name = (
        f"{branch_prefix}{repo_name}" if repo_name else f"{branch_prefix}main"
    )
    notice(f"Using production branch '{production_branch}' for durable PR operations")

    composer_json = workspace / "composer.json"
    composer_lock = workspace / "composer.lock"

    php_requirement = None
    if composer_json.exists():
        try:
            composer_data = json.loads(composer_json.read_text(encoding="utf-8"))
            config = composer_data.get("config") or {}
            if isinstance(config, dict):
                platform = config.get("platform") or {}
                if isinstance(platform, dict):
                    php_requirement = platform.get("php")
        except json.JSONDecodeError as exc:
            warning(f"Failed to parse composer.json: {exc}")

    if not php_requirement and composer_lock.exists():
        try:
            lock_data = json.loads(composer_lock.read_text(encoding="utf-8"))
            platform = lock_data.get("platform") or {}
            if isinstance(platform, dict):
                php_requirement = platform.get("php")
        except json.JSONDecodeError:
            pass

    def list_php_alternatives() -> List[str]:
        try:
            proc = subprocess.run(
                ["update-alternatives", "--list", "php"],
                capture_output=True,
                text=True,
                check=True,
            )
            return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except (subprocess.CalledProcessError, FileNotFoundError):
            return []

    php_alternatives = list_php_alternatives()

    def select_php_binary(requirement: Optional[str]) -> Optional[str]:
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
                    if re.search(fr"php{major}\.?(?:{minor})?", alternative):
                        return alternative
        return php_alternatives[0] if php_alternatives else None

    desired_php = select_php_binary(php_requirement)
    if desired_php:
        try:
            subprocess.run(
                ["update-alternatives", "--set", "php", desired_php],
                check=True,
                capture_output=True,
                text=True,
            )
            notice(f"Switched PHP runtime to {desired_php} for Composer operations")
        except subprocess.CalledProcessError as exc:
            warning(f"Failed to switch PHP binary to {desired_php}: {exc.stderr or exc}")
    else:
        if php_requirement:
            warning(f"Could not resolve PHP interpreter for requirement '{php_requirement}'")

    if not (workspace / ".git").exists():
        warning("Workspace is not a git repository; skipping durable branch operations")
        sync_status = "detached"
    else:
        sync_status = ensure_branch(workspace, branch_name, production_branch)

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
        composer_version = run(["composer", "--version"], cwd=workspace, capture_output=True).stdout.strip()
        notice(composer_version)

    def collect_audit_results(notice_message: Optional[str] = None) -> Dict[str, Dict[str, str]]:
        advisories: Dict[str, Dict[str, str]] = {}
        if not composer_path or not composer_json.exists():
            return advisories

        audit_commands = [
            ("locked", ["composer", "audit", "--format=json", "--locked", "--no-interaction"]),
            ("standard", ["composer", "audit", "--format=json", "--no-interaction"]),
        ]

        fallback_added: List[str] = []
        for label, command in audit_commands:
            proc = run(command, cwd=workspace, capture_output=True)
            output = proc.stdout.strip()
            if proc.returncode not in (0, 1):
                warning(
                    f"composer audit ({label}) exited with {proc.returncode}: {proc.stderr.strip()}"
                )
            if not output:
                continue
            parsed = parse_audit(output)
            for package, entry in parsed.items():
                if package not in advisories:
                    advisories[package] = entry
                    if label == "standard":
                        fallback_added.append(package)
        if notice_message and fallback_added:
            notice(
                notice_message + ", ".join(sorted(fallback_added))
            )
        return advisories

    vulnerabilities = collect_audit_results(
        "composer audit without --locked reported advisories: "
    )

    resolved: List[Dict] = []
    skipped: List[Dict] = []

    if vulnerabilities and composer_path:
        packages = sorted(vulnerabilities.keys())
        notice("Attempting composer update for " + ", ".join(packages))
        update_proc = run(
            [
                "composer",
                "update",
                "--with-all-dependencies",
                "--no-interaction",
                "--no-progress",
                "--no-scripts",
                "--no-plugins",
                *packages,
            ],
            cwd=workspace,
            capture_output=True,
        )
        if update_proc.returncode != 0:
            warning(
                f"composer update failed (exit {update_proc.returncode}): {update_proc.stderr.strip()}"
            )
            for package, entry in vulnerabilities.items():
                skipped.append(
                    {
                        "package": package,
                        "advisory_id": entry["advisory_id"],
                        "reason": "update-failed",
                        "justification": update_proc.stderr.strip()[:240],
                    }
                )
        else:
            notice("composer update completed successfully")

    versions_after = load_lock_versions(composer_lock)

    remaining = collect_audit_results()

    for package, entry in vulnerabilities.items():
        if any(item.get("package") == package for item in skipped):
            continue
        initial_version = versions_before.get(package, "")
        updated_version = versions_after.get(package, "")
        if package not in remaining:
            resolved.append(
                {
                    "package": package,
                    "current_version": initial_version,
                    "target_version": updated_version,
                    "advisory_id": entry["advisory_id"],
                    "severity": entry["severity"],
                    "notes": entry["title"],
                }
            )

    unknown: List[Dict] = []
    for package, entry in remaining.items():
        unknown.append(
            {
                "package": package,
                "advisory_id": entry["advisory_id"],
                "recommended_fix": entry.get("recommended") or "manual",
                "notes": entry.get("title") or "Needs review",
            }
        )

    pr_number = None
    pr_url = None
    pr_status = "unchanged"

    if resolved and sync_status not in {"conflict", "detached"}:
        diff = run(["git", "status", "--porcelain"], cwd=workspace, capture_output=True)
        if diff.stdout.strip():
            configure_git_identity(workspace)
            run(["git", "add", "composer.json", "composer.lock"], cwd=workspace)
            run(["git", "commit", "-m", "chore: apply composer security updates"], cwd=workspace, check=True)
            token = os.environ.get("GITHUB_TOKEN")
            if token:
                push_branch(workspace, repo, branch_name, token)
                client = GitHubClient(
                    token=token,
                    api_url=os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                )
                pr = ensure_pr(client, repo, owner, branch_name, production_branch)
                pr_number = pr.get("number") if pr else None
                pr_url = pr.get("html_url") if pr else None
            else:
                warning("GITHUB_TOKEN missing; unable to push durable branch")
            pr_status = "updated"

    return Outcome(
        resolved=resolved,
        skipped=skipped,
        unknown=unknown,
        branch=branch_name,
        pr_number=pr_number,
        pr_url=pr_url,
        pr_status=pr_status,
        sync_status=sync_status,
        composer_version=composer_version,
        production_branch=production_branch,
    )


outcome = perform_run()

workspace = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
policy_input = (
    os.environ.get("INPUT_POLICY_PATH")
    or os.environ.get("INPUT_POLICY-PATH")
    or ".github/composer-sentinel.yml"
)
policy_path = (workspace / policy_input).resolve()
policy_hash = hashlib.sha256(policy_path.read_bytes()).hexdigest() if policy_path.exists() else ""

payload = {
    "repo": os.environ.get("GITHUB_REPOSITORY", "unknown/repo"),
    "run_id": os.environ.get("GITHUB_RUN_ID", "0"),
    "timestamp": datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat(),
    "production_branch": outcome.production_branch,
    "policy_path": str(policy_path),
    "policy_hash": policy_hash,
    "allow_self_update": (
        (
            os.environ.get("INPUT_ALLOW_SELF_UPDATE")
            or os.environ.get("INPUT_ALLOW-SELF-UPDATE")
            or "false"
        ).lower()
        == "true"
    ),
    "composer_version": outcome.composer_version,
    "composer_audit": {
        "advisories": outcome.resolved,
        "skipped": outcome.skipped,
        "unknown": outcome.unknown,
    },
    "sync": {"status": outcome.sync_status},
    "renovate_guard_mode": (
        os.environ.get("INPUT_RENOVATE_GUARD_MODE")
        or os.environ.get("INPUT_RENOVATE-GUARD-MODE")
        or "off"
    ),
    "renovate_signals": {},
    "durable_pr": {
        "branch": outcome.branch,
        "number": outcome.pr_number,
        "url": outcome.pr_url,
        "status": outcome.pr_status,
    },
}

output_path = Path(os.environ.get("SENTINEL_REQUEST_PATH"))
output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

create_automerge_request() {
  local output="$1"
  python3 - "$output" <<'PY'
import json
import os
from pathlib import Path

output_path = Path(os.environ.get("AUTOMERGE_REQUEST_PATH"))
repo = os.environ.get("GITHUB_REPOSITORY", "unknown/repo")
run_id = os.environ.get("GITHUB_RUN_ID", "0")

payload = {
    "repo": repo,
    "run_id": run_id,
    "pr_number": 0,
    "merge_method": "merge",
    "required_checks": [],
    "checks_ok": False,
    "allow_merge": False,
}

output_path.write_text(json.dumps(payload), encoding="utf-8")
PY
}

main() {
  if [[ $# -lt 1 ]]; then
    echo "::error::Missing command. Expected 'sentinel' or 'automerge'." >&2
    exit 64
  fi

  local command="$1"
  shift || true

  case "${command}" in
    sentinel)
      if ! has_flag "--request" "$@"; then
        local req="/tmp/sentinel-request.json"
        export SENTINEL_REQUEST_PATH="${req}"
        create_sentinel_request "${req}"
        set -- --request "${req}" "$@"
      fi
      exec "$(resolve_script "sentinel")" "$@"
      ;;
    automerge)
      if ! has_flag "--request" "$@"; then
        local req="/tmp/automerge-request.json"
        export AUTOMERGE_REQUEST_PATH="${req}"
        create_automerge_request "${req}"
        set -- --request "${req}" "$@"
      fi
      exec "$(resolve_script "automerge")" "$@"
      ;;
    *)
      echo "::error::Unknown command '${command}'. Supported commands: sentinel, automerge." >&2
      exit 64
      ;;
  esac
}

main "$@"
