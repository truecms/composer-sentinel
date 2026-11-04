#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
export SENTINEL_SRC_DIR="${SCRIPT_DIR}"

usage() {
  cat <<'USAGE' >&2
Usage: automerge --request <path> [--output json] [--simulate <pending|blocked>]

Required flags:
  --request   Path to JSON payload describing the durable PR state.

Optional flags:
  --output    Only "json" supported (default: json)
  --simulate  Force a specific outcome (pending|blocked).
USAGE
}

REQUEST=""
OUTPUT_FORMAT="json"
SIMULATE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --request)
      [[ $# -ge 2 ]] || { echo "::error::Missing value for --request" >&2; usage; exit 64; }
      REQUEST="$2"
      shift 2
      ;;
    --output)
      [[ $# -ge 2 ]] || { echo "::error::Missing value for --output" >&2; usage; exit 64; }
      OUTPUT_FORMAT="$2"
      shift 2
      ;;
    --simulate)
      [[ $# -ge 2 ]] || { echo "::error::Missing value for --simulate" >&2; usage; exit 64; }
      SIMULATE="$2"
      shift 2
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    --*)
      echo "::warning::Unknown flag '$1' ignored" >&2
      shift
      ;;
    *)
      echo "::warning::Ignoring positional argument '$1'" >&2
      shift
      ;;
  esac
done

if [[ -z "${REQUEST}" ]]; then
  echo "::error::Missing --request payload" >&2
  usage
  exit 64
fi

if [[ ! -f "${REQUEST}" ]]; then
  echo "::error::Request file '${REQUEST}' not found" >&2
  exit 66
fi

if [[ "${OUTPUT_FORMAT}" != "json" ]]; then
  echo "::error::Unsupported output format '${OUTPUT_FORMAT}'. Only 'json' is supported." >&2
  exit 65
fi

case "$SIMULATE" in
  ""|pending|blocked) ;;
  *)
    echo "::error::Unsupported simulate mode '$SIMULATE'" >&2
    exit 65
    ;;
esac

python3 - "${REQUEST}" "${SIMULATE}" <<'PY'
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SRC_DIR = Path(os.environ.get("SENTINEL_SRC_DIR", Path(__file__).parent if "__file__" in dir() else "."))
sys.path.insert(0, str(SRC_DIR))
from security import is_allowed_token_env as _is_allowed_token_env, is_valid_repo  # type: ignore
from automerge_guard import (  # type: ignore
    evaluate_all_checks,
    resolve_sentinel_actor,
    select_durable_pull,
    validate_changed_files,
    validate_pull_identity,
)
from verification import merge_refusal as verification_refusal  # type: ignore

SUCCESS_CHECK_CONCLUSIONS = {"success", "neutral", "skipped"}
SUCCESS_STATUS_STATES = {"success"}
SIMULATION_PENDING = "pending"
SIMULATION_BLOCKED = "blocked"
CONFLICT_LABEL = "composer-sentinel::merge-conflict"


def shorten_sha(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    return text[:7]


def escape_summary_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").strip()
    return text.replace("|", "\\|")


def format_branch_details(block: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(block, dict):
        return None
    ref = block.get("ref")
    sha = block.get("sha")
    repo = block.get("repo")
    if not ref and not sha:
        return None
    parts: List[str] = []
    if repo and isinstance(repo, str):
        parts.append(repo)
    if ref and isinstance(ref, str):
        parts.append(ref)
    label = " / ".join(parts) if parts else None
    sha_short = shorten_sha(sha)
    if sha_short:
        if label:
            return f"{label} (`{sha_short}`)"
        return f"`{sha_short}`"
    return label


def write_step_summary(summary: Dict[str, Any]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    lines: List[str] = ["## Composer Sentinel Automerge\n\n"]

    overview_rows: List[Tuple[str, str]] = []

    repo = summary.get("repo")
    if isinstance(repo, str) and repo:
        overview_rows.append(("Repository", repo))

    result = str(summary.get("result") or "unknown")
    reason = summary.get("reason")
    merge_method = summary.get("merge_method") or "merge"
    merge_sha = shorten_sha(summary.get("merge_sha"))
    outcome_display = result.capitalize()
    if result == "merged":
        outcome_display = f"Merged ({merge_method})"
        if merge_sha:
            outcome_display += f" `{merge_sha}`"
    elif reason:
        outcome_display = f"{outcome_display} — {reason}"
    elif result == "skipped":
        outcome_display = "Skipped"
    overview_rows.append(("Outcome", outcome_display))

    branch_details = summary.get("branch_candidates") or []
    if isinstance(branch_details, list) and branch_details:
        overview_rows.append(("Durable Branch Candidates", ", ".join(branch_details)))

    pr_info = summary.get("pr") if isinstance(summary.get("pr"), dict) else None
    if pr_info:
        number = pr_info.get("number")
        title = pr_info.get("title") or "Durable PR"
        url = pr_info.get("url")
        if url and number:
            pr_cell = f"[#{number}]({url})"
        elif url:
            pr_cell = f"[{title}]({url})"
        elif number:
            pr_cell = f"#{number}"
        else:
            pr_cell = title
        state = pr_info.get("state")
        if state:
            pr_cell += f" — {state}"
        overview_rows.append(("Pull Request", pr_cell))

    head_block = summary.get("head") if isinstance(summary.get("head"), dict) else None
    head_display = format_branch_details(head_block)
    if head_display:
        overview_rows.append(("Source Branch", head_display))

    base_block = summary.get("base") if isinstance(summary.get("base"), dict) else None
    base_display = format_branch_details(base_block)
    if base_display:
        overview_rows.append(("Target Branch", base_display))

    if merge_sha and result == "merged":
        overview_rows.append(("Merge Commit", f"`{merge_sha}`"))

    conflict_issue = summary.get("conflict_issue")
    if conflict_issue:
        overview_rows.append(("Conflict Issue", f"#{conflict_issue}"))

    checks = summary.get("checks") if isinstance(summary.get("checks"), list) else []
    required_checks = summary.get("required_checks") if isinstance(summary.get("required_checks"), list) else []
    if required_checks:
        overview_rows.append(("Required Checks", str(len(required_checks))))

    def render_table(rows: List[Tuple[str, str]]) -> str:
        if not rows:
            return ""
        table_lines = ["| Item | Details |\n", "| --- | --- |\n"]
        for key, value in rows:
            display = value if value else "n/a"
            table_lines.append(
                f"| {escape_summary_cell(key)} | {escape_summary_cell(display)} |\n"
            )
        return "".join(table_lines)

    overview_table = render_table(overview_rows)
    if overview_table:
        lines.append(overview_table)
        lines.append("\n")

    if result == "merged" and head_block and base_block:
        head_ref = head_block.get("ref")
        base_ref = base_block.get("ref")
        head_sha_short = shorten_sha(head_block.get("sha"))
        base_sha_short = shorten_sha(base_block.get("sha"))
        if head_ref and head_sha_short and base_ref and base_sha_short:
            lines.append(
                f"Automerge merged `{head_sha_short}` from `{head_ref}` into `{base_ref}` (base `{base_sha_short}`).\n\n"
            )

    if reason and result == "skipped":
        lines.append(f"Composer Sentinel Automerge skipped this run because {reason}.\n\n")

    if checks:
        lines.append("### Required Checks\n\n")
        lines.append("| Check | Outcome | Source |\n")
        lines.append("| --- | --- | --- |\n")
        for check in checks:
            name = escape_summary_cell(check.get("name"))
            outcome = escape_summary_cell(check.get("state") or "unknown")
            source = escape_summary_cell(check.get("source") or "status")
            lines.append(f"| {name} | {outcome} | {source} |\n")
        lines.append("\n")

    files = summary.get("files") if isinstance(summary.get("files"), list) else []
    files_error = summary.get("files_error")
    files_truncated = bool(summary.get("files_truncated"))
    max_files = 200
    if files and len(files) > max_files:
        files_truncated = True
        files = files[:max_files]
    if files:
        lines.append("### Changed Files\n\n")
        lines.append("| File | Status | + | - |\n")
        lines.append("| --- | --- | --- | --- |\n")
        for entry in files:
            filename = entry.get("filename")
            status = entry.get("status")
            additions = entry.get("additions")
            deletions = entry.get("deletions")
            blob_url = entry.get("blob_url")
            display_name = escape_summary_cell(filename or "unknown")
            if blob_url:
                display_name = f"[{display_name}]({blob_url})"
            lines.append(
                "| "
                + display_name
                + " | "
                + escape_summary_cell(status or "modified")
                + " | "
                + escape_summary_cell(additions)
                + " | "
                + escape_summary_cell(deletions)
                + " |\n"
            )
        lines.append("\n")
        if files_truncated:
            lines.append(
                "Only a subset of files is listed here. View the pull request for the full diff.\n\n"
            )
    elif files_error:
        lines.append(f"### Changed Files\n\nUnable to load changed files: {files_error}.\n\n")
    elif summary.get("result") == "merged":
        lines.append("### Changed Files\n\nNo file changes detected.\n\n")

    try:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.writelines(lines)
    except OSError as exc:
        log("warning", f"Failed to write GitHub summary: {exc}")


class GitHubError(Exception):
    def __init__(self, status: int, payload: Any):
        self.status = status
        self.payload = payload
        message = payload.get("message") if isinstance(payload, dict) else str(payload)
        super().__init__(message)


def _escape_workflow_cmd(value: str) -> str:
    return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def log(level: str, message: str) -> None:
    print(f"::{level}::{_escape_workflow_cmd(message)}", file=sys.stderr)


def group(title: str) -> None:
    print(f"::group::{_escape_workflow_cmd(title)}", file=sys.stderr)


def endgroup() -> None:
    print("::endgroup::", file=sys.stderr)


def read_payload(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log("error", f"Failed to parse request JSON: {exc}")
        sys.exit(65)


def normalise_string_list(value: Any) -> List[str]:
    if isinstance(value, list):
        result = []
        for item in value:
            if isinstance(item, str) and item.strip():
                candidate = item.strip()
                if candidate not in result:
                    result.append(candidate)
        return result
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def hashed_merge_sha(repo: str, run_id: str, pr_number: int, branch_name: Optional[str]) -> str:
    key = f"{repo}:{run_id}:{pr_number}:{branch_name or ''}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class GitHubAPI:
    def __init__(self, repo: str, token: str):
        self.repo = repo
        self.token = token
        self.api_root = resolve_api_root()
        self.base_url = f"{self.api_root}/repos/{repo}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        accept: Optional[str] = None,
        absolute: bool = False,
    ) -> Tuple[int, Any]:
        query = ""
        if params:
            encoded = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
            if encoded:
                query = f"?{encoded}"
        base = self.api_root if absolute else self.base_url
        url = f"{base}{path}{query}"
        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
        request = urllib.request.Request(url, data=body, method=method.upper())
        request.add_header("Authorization", f"Bearer {self.token}")
        request.add_header("Accept", accept or "application/vnd.github+json")
        request.add_header("User-Agent", "composer-sentinel-automerge/1.0")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                raw = response.read()
                if not raw:
                    return response.getcode(), None
                try:
                    return response.getcode(), json.loads(raw.decode(charset))
                except json.JSONDecodeError:
                    return response.getcode(), raw.decode(charset)
        except urllib.error.HTTPError as exc:
            error_raw = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(error_raw)
            except json.JSONDecodeError:
                parsed = {"message": error_raw.strip() or f"HTTP {exc.code}"}
            raise GitHubError(exc.code, parsed)

    def get_pull(self, number: int) -> Dict[str, Any]:
        _, data = self._request("GET", f"/pulls/{number}")
        return data or {}

    def list_open_pulls(
        self,
        *,
        head: Optional[str] = None,
        per_page: int = 100,
        max_pages: int = 5,
    ) -> List[Dict[str, Any]]:
        pulls: List[Dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            params: Dict[str, Any] = {"state": "open", "per_page": per_page, "page": page}
            if head:
                params["head"] = head
            _, data = self._request("GET", "/pulls", params=params)
            if not isinstance(data, list):
                break
            pulls.extend(data)
            if len(data) < per_page:
                break
        return pulls

    def list_pull_files(
        self,
        number: int,
        *,
        per_page: int = 100,
        max_pages: int = 10,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        files: List[Dict[str, Any]] = []
        truncated = False
        for page in range(1, max_pages + 1):
            params = {"per_page": per_page, "page": page}
            _, data = self._request("GET", f"/pulls/{number}/files", params=params)
            if not isinstance(data, list):
                break
            files.extend(data)
            if len(data) < per_page:
                break
        else:
            truncated = True
        return files, truncated

    def get_commit_status(self, sha: str) -> Dict[str, Any]:
        _, data = self._request("GET", f"/commits/{sha}/status")
        return data or {}

    def list_check_runs(
        self,
        sha: str,
        *,
        per_page: int = 100,
        max_pages: int = 10,
    ) -> List[Dict[str, Any]]:
        runs: List[Dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            params = {"per_page": per_page, "page": page, "filter": "latest"}
            _, data = self._request("GET", f"/commits/{sha}/check-runs", params=params)
            batch = data.get("check_runs") if isinstance(data, dict) else None
            if not isinstance(batch, list):
                break
            runs.extend(batch)
            total = data.get("total_count")
            if len(batch) < per_page or (isinstance(total, int) and len(runs) >= total):
                break
        else:
            raise GitHubError(0, {"message": "Too many check runs to evaluate"})
        return runs

    def get_authenticated_user(self) -> Dict[str, Any]:
        _, data = self._request("GET", "/user", absolute=True)
        return data or {}

    def merge_pull(self, number: int, method: str, sha: Optional[str] = None) -> Dict[str, Any]:
        body: Dict[str, Any] = {"merge_method": method}
        if sha:
            # GitHub rejects the merge if the head moved after we evaluated it.
            body["sha"] = sha
        _, data = self._request("PUT", f"/pulls/{number}/merge", data=body)
        return data or {}

    def update_pull_base(self, number: int, base: str) -> Dict[str, Any]:
        _, data = self._request("PATCH", f"/pulls/{number}", data={"base": base})
        return data or {}

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        _, data = self._request(
            "GET",
            "/issues",
            params={"state": state, "labels": labels},
        )
        return data if isinstance(data, list) else []

    def create_issue(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        _, data = self._request("POST", "/issues", data=payload)
        return data or {}

    def update_issue(self, number: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        _, data = self._request("PATCH", f"/issues/{number}", data=payload)
        return data or {}


def select_token(payload: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    git_actor = payload.get("git_actor") if isinstance(payload, dict) else None
    preferred_secret = None
    if isinstance(git_actor, dict):
        token_secret = git_actor.get("token_secret")
        if isinstance(token_secret, str) and token_secret.strip():
            candidate_name = token_secret.strip()
            if _is_allowed_token_env(candidate_name):
                preferred_secret = candidate_name
            else:
                log("warning", f"token_secret '{candidate_name}' is not in the allowed pattern; ignoring")
    candidates: List[Tuple[str, str]] = []
    if preferred_secret:
        env_value = os.environ.get(preferred_secret)
        if env_value:
            candidates.append((preferred_secret, env_value))
    for env_var in ("GITHUB_TOKEN", "COMPOSER_SENTINEL_TOKEN"):
        env_value = os.environ.get(env_var)
        if env_value:
            candidates.append((env_var, env_value))
    if not candidates:
        return None, None
    return candidates[0]


def resolve_api_root() -> str:
    raw = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").strip().rstrip("/")
    parsed = urllib.parse.urlparse(raw)
    local_hosts = {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in local_hosts):
        return raw
    log("warning", f"Ignoring unsupported GITHUB_API_URL '{raw}'")
    return "https://api.github.com"


def discover_pull_request(
    api: GitHubAPI,
    repo: str,
    pr_number: int,
    branch_candidates: List[str],
) -> Optional[Dict[str, Any]]:
    if pr_number > 0:
        log("notice", f"Attempting to load PR #{pr_number}")
        return api.get_pull(pr_number)
    pull = select_durable_pull(api, repo, branch_candidates)
    if pull:
        head_ref = (pull.get("head") or {}).get("ref")
        log("notice", f"Found durable PR #{pull.get('number')} on '{head_ref}'")
    else:
        log("notice", f"No open same-repository PR found for durable branches {branch_candidates}")
    return pull


def wait_for_mergeable(api: GitHubAPI, number: int, attempts: int = 5, delay: float = 1.0) -> Dict[str, Any]:
    pr_data: Dict[str, Any] = {}
    for attempt in range(1, attempts + 1):
        pr_data = api.get_pull(number)
        mergeable = pr_data.get("mergeable")
        mergeable_state = pr_data.get("mergeable_state")
        log("notice", f"PR #{number} mergeable_state='{mergeable_state}' mergeable={mergeable}")
        if mergeable is not None:
            break
        time.sleep(delay)
        delay = min(delay * 2, 5.0)
    return pr_data


def evaluate_required_checks(
    api: GitHubAPI,
    sha: str,
    required_checks: List[str],
) -> Tuple[bool, List[str], List[Dict[str, str]]]:
    summaries: List[str] = []
    all_ok = True
    detailed: List[Dict[str, str]] = []
    status_payload = api.get_commit_status(sha)
    status_map: Dict[str, str] = {}
    for entry in status_payload.get("statuses", []):
        context = entry.get("context")
        state = entry.get("state")
        if isinstance(context, str) and isinstance(state, str):
            status_map[context] = state
    check_map: Dict[str, str] = {}
    for run in api.list_check_runs(sha):
        name = run.get("name")
        conclusion = run.get("conclusion")
        status = run.get("status")
        if isinstance(name, str):
            check_map[name] = conclusion or status or "unknown"
    for check in required_checks:
        if check in check_map:
            outcome = check_map[check]
            summaries.append(f"Check run '{check}' -> {outcome}")
            detailed.append(
                {
                    "name": check,
                    "state": str(outcome or "unknown"),
                    "source": "check-run",
                }
            )
            if str(outcome).lower() not in SUCCESS_CHECK_CONCLUSIONS:
                all_ok = False
        elif check in status_map:
            outcome = status_map[check]
            summaries.append(f"Status '{check}' -> {outcome}")
            detailed.append(
                {
                    "name": check,
                    "state": str(outcome or "unknown"),
                    "source": "status",
                }
            )
            if str(outcome).lower() not in SUCCESS_STATUS_STATES:
                all_ok = False
        else:
            summaries.append(f"Check '{check}' missing on commit {sha}")
            detailed.append(
                {"name": check, "state": "missing", "source": "missing"}
            )
            all_ok = False
    return all_ok, summaries, detailed


def ensure_conflict_issue(
    api: GitHubAPI,
    repo: str,
    pr_number: int,
    reason: str,
    *,
    test_mode: bool = False,
) -> Optional[int]:
    title = f"Composer Sentinel merge conflict for PR #{pr_number}"
    body = (
        f"Composer Sentinel cannot merge PR #{pr_number} in {repo} because {reason}.\n\n"
        "Resolve the conflicts manually and rerun the workflow to retry automerge."
    )

    if test_mode:
        log("notice", f"[test-mode] Would create/update conflict issue: {title}")
        return None

    try:
        existing = api.list_issues(state="open", labels=CONFLICT_LABEL)
    except GitHubError as exc:  # pragma: no cover - network errors are rare
        log("warning", f"Failed to query existing conflict issues: {exc}")
        existing = []

    for issue in existing:
        if issue.get("title") == title:
            number = issue.get("number")
            if number:
                try:
                    api.update_issue(
                        int(number),
                        {"body": body, "state": "open"},
                    )
                except GitHubError as exc:
                    log("warning", f"Failed to update conflict issue #{number}: {exc}")
                return int(number)

    payload = {
        "title": title,
        "body": body,
        "labels": [CONFLICT_LABEL],
    }
    try:
        created = api.create_issue(payload)
        number = created.get("number")
        if number:
            log("notice", f"Opened merge conflict issue #{number} ({title})")
            return int(number)
    except GitHubError as exc:  # pragma: no cover - network errors are rare
        log("warning", f"Failed to create merge conflict issue: {exc}")
    return None


request_path = Path(sys.argv[1])
simulate = sys.argv[2]

payload = read_payload(request_path)
repo = payload.get("repo", "unknown/repo")
if not is_valid_repo(repo):
    log("error", f"Invalid repository format: {repo!r}")
    sys.exit(64)
run_id = str(payload.get("run_id", "0"))
pr_number = int(payload.get("pr_number", 0)) if payload.get("pr_number") else 0
merge_method = str(payload.get("merge_method", "merge") or "merge").lower()
required_checks = normalise_string_list(payload.get("required_checks", []))
# Only an explicit `checks_ok: false` (hand-written or simulation requests)
# short-circuits; otherwise required checks are read live from the PR head.
checks_ok_flag = payload.get("checks_ok") is not False
allow_merge = bool(payload.get("allow_merge", False))
force_merge = bool(payload.get("force_merge", False))
branch_name = payload.get("branch_name")
branch_candidates = normalise_string_list(payload.get("branch_candidates", []))
production_branch = payload.get("production_branch")
pr_base = payload.get("pr_base") or production_branch
configured_actor = payload.get("sentinel_actor")

if not branch_candidates and branch_name:
    branch_candidates = [branch_name]

summary_state: Dict[str, Any] = {
    "repo": repo,
    "run_id": run_id,
    "branch_candidates": branch_candidates,
    "merge_method": merge_method,
    "required_checks": required_checks,
    "allow_merge": allow_merge,
    "force_merge": force_merge,
    "result": None,
    "reason": None,
    "pr": None,
    "head": {},
    "base": {},
    "merge_sha": None,
    "files": [],
    "files_truncated": False,
    "files_error": None,
    "checks": [],
    "conflict_issue": None,
}


def finalize(result_payload: Dict[str, Any], *, exit_code: int = 0) -> None:
    summary_state["result"] = result_payload.get("result")
    if "reason" in result_payload and result_payload.get("reason"):
        summary_state["reason"] = result_payload.get("reason")
    if result_payload.get("merge_sha"):
        summary_state["merge_sha"] = result_payload.get("merge_sha")
    if result_payload.get("conflict_issue"):
        summary_state["conflict_issue"] = result_payload.get("conflict_issue")
    if result_payload.get("number"):
        pr_block = summary_state.get("pr")
        if isinstance(pr_block, dict) and not pr_block.get("number"):
            pr_block["number"] = result_payload.get("number")
    try:
        write_step_summary(summary_state)
    except Exception as exc:  # pragma: no cover - defensive
        log("warning", f"Failed to write automerge summary: {exc}")
    print(json.dumps(result_payload))
    sys.exit(exit_code)


def capture_pr_metadata(pr_payload: Dict[str, Any]) -> None:
    pr_number_value = pr_payload.get("number")
    summary_state["pr"] = {
        "number": pr_number_value,
        "title": pr_payload.get("title"),
        "url": pr_payload.get("html_url"),
        "state": pr_payload.get("state"),
    }
    head = pr_payload.get("head") or {}
    base = pr_payload.get("base") or {}
    head_repo = (head.get("repo") or {}).get("full_name") if isinstance(head, dict) else None
    base_repo = (base.get("repo") or {}).get("full_name") if isinstance(base, dict) else None
    summary_state["head"] = {
        "ref": head.get("ref"),
        "sha": head.get("sha"),
        "repo": head_repo,
    }
    summary_state["base"] = {
        "ref": base.get("ref"),
        "sha": base.get("sha"),
        "repo": base_repo,
    }
    head_ref = head.get("ref")
    if head_ref:
        existing = summary_state.get("branch_candidates") or []
        if isinstance(existing, list) and head_ref not in existing:
            existing.append(head_ref)
            summary_state["branch_candidates"] = existing

if simulate == SIMULATION_PENDING:
    finalize(
        {
            "result": "skipped",
            "reason": "Required checks still pending or failing.",
        }
    )
if simulate == SIMULATION_BLOCKED:
    finalize(
        {
            "result": "blocked",
            "reason": "Policy requires manual approval before merging.",
        }
    )

if not allow_merge and not force_merge:
    finalize(
        {"result": "blocked", "reason": "Auto-merge disabled by policy."}
    )

if required_checks and not checks_ok_flag:
    finalize(
        {
            "result": "skipped",
            "reason": "Required checks marked as failing in request payload.",
        }
    )

test_mode = os.environ.get("AUTOMERGE_TEST_MODE")
if test_mode:
    group("Automerge Request Summary")
    log("notice", f"Repository: {repo}")
    log("notice", f"Branch candidates: {branch_candidates or ['<unknown>']}")
    log("notice", f"Merge method: {merge_method}")
    log("notice", f"Required checks: {required_checks or ['<none>']}")
    log("notice", f"Allow merge: {allow_merge} force: {force_merge}")
    endgroup()
    if pr_number:
        summary_state["pr"] = {"number": pr_number, "title": "Durable PR (test mode)"}
    if test_mode.lower() == "conflict":
        reason = "Simulated merge conflict"
        issue_number = ensure_conflict_issue(
            GitHubAPI(repo, "dummy"),  # type: ignore[arg-type]
            repo,
            pr_number or 0,
            reason,
            test_mode=True,
        )
        summary_state["conflict_issue"] = issue_number or 0
        finalize(
            {
                "result": "skipped",
                "reason": reason,
                "number": pr_number,
                "conflict_issue": issue_number or 0,
            }
        )
    if required_checks and not checks_ok_flag:
        finalize(
            {
                "result": "skipped",
                "reason": "Checks not satisfied in test mode.",
                "number": pr_number,
            }
        )
    merge_sha = hashed_merge_sha(repo, run_id, pr_number, branch_name)
    result = {
        "result": "merged",
        "merge_sha": merge_sha,
        "method": merge_method,
        "number": pr_number,
        "branch": branch_name,
    }
    finalize(result)

secret_name, token_value = select_token(payload)
if not token_value:
    log("error", "No GitHub token available for automerge.")
    finalize(
        {"result": "blocked", "reason": "Missing GitHub token for automerge."}
    )

api = GitHubAPI(repo, token_value)

group("Automerge Request Summary")
log("notice", f"Repository: {repo}")
log("notice", f"Merge method: {merge_method}")
log("notice", f"Branch candidates: {branch_candidates or ['<unknown>']}")
log("notice", f"Durable PR base: {pr_base or '<unspecified>'}")
log("notice", f"Required checks: {required_checks or ['<none>']}")
log("notice", f"Allow merge: {allow_merge} force: {force_merge}")
if secret_name:
    log("notice", f"Using token from '{secret_name}' environment variable")
endgroup()

sentinel_actor, actor_source = resolve_sentinel_actor(configured_actor, api, secret_name)
if not sentinel_actor:
    log(
        "error",
        "Unable to determine the Sentinel actor; set the 'sentinel-actor' input or git.actor.username.",
    )
    finalize(
        {"result": "blocked", "reason": "Sentinel actor could not be determined."}
    )
log("notice", f"Sentinel actor: {sentinel_actor} ({actor_source})")

pr_data = discover_pull_request(api, repo, pr_number, branch_candidates)
if not pr_data:
    log("warning", "No open pull request found for durable branch.")
    finalize(
        {"result": "skipped", "reason": "No open durable pull request found."}
    )

pr_number = pr_data.get("number")
if not pr_number:
    log("warning", "Discovered pull request missing number.")
    finalize(
        {"result": "skipped", "reason": "Unable to determine pull request number."}
    )

capture_pr_metadata(pr_data)

identity_problem = validate_pull_identity(pr_data, repo, branch_candidates, sentinel_actor)
if identity_problem:
    log("warning", f"Refusing to merge PR #{pr_number}: {identity_problem}")
    finalize({"result": "blocked", "reason": identity_problem, "number": pr_number})

html_url = pr_data.get("html_url")
head = pr_data.get("head") or {}
base = pr_data.get("base") or {}
head_sha = head.get("sha")
head_ref = head.get("ref")
base_ref = base.get("ref")
log("notice", f"Evaluating PR #{pr_number} ({html_url or 'no url'})")
log("notice", f"Head ref '{head_ref}' @ {head_sha}")
log("notice", f"Base ref '{base_ref}'")

def enforce_composer_only_files() -> None:
    """Load the PR file list and refuse the merge unless only Composer files change."""
    try:
        files, truncated = api.list_pull_files(int(pr_number))
        summary_state["files"] = files
        summary_state["files_truncated"] = truncated
        summary_state["files_error"] = None
    except GitHubError as exc:
        log("warning", f"Failed to load pull request files: {exc}")
        summary_state["files_error"] = str(exc)
        finalize(
            {"result": "skipped", "reason": "Failed to load pull request files.", "number": pr_number}
        )
    files_problem = validate_changed_files(files, truncated)
    if files_problem:
        log("warning", f"Refusing to merge PR #{pr_number}: {files_problem}")
        finalize({"result": "blocked", "reason": files_problem, "number": pr_number})


enforce_composer_only_files()

def base_problem(pull: Dict[str, Any]) -> Optional[str]:
    current = (pull.get("base") or {}).get("ref")
    if pr_base and current != pr_base:
        return f"Pull request base is '{current}', expected '{pr_base}'"
    return None


def head_changed(pull: Dict[str, Any]) -> bool:
    return (pull.get("head") or {}).get("sha") != head_sha


if pr_base and base_ref != pr_base:
    group("Re-target Pull Request")
    log("notice", f"Updating PR base from {base_ref} to {pr_base}")
    try:
        api.update_pull_base(int(pr_number), pr_base)
        log("notice", "Requested pull request base change")
    except GitHubError as exc:
        log("warning", f"Failed to retarget base branch: {exc}")
        endgroup()
        finalize(
            {"result": "blocked", "reason": f"Failed to retarget pull request to '{pr_base}'.", "number": pr_number}
        )
    endgroup()
    pr_data = api.get_pull(int(pr_number))
    base = pr_data.get("base") or {}
    base_ref = base.get("ref")
    capture_pr_metadata(pr_data)
    retarget_problem = base_problem(pr_data)
    if retarget_problem:
        log("warning", f"Refusing to merge PR #{pr_number}: {retarget_problem}")
        finalize({"result": "blocked", "reason": retarget_problem, "number": pr_number})
    if head_changed(pr_data):
        finalize(
            {"result": "skipped", "reason": "Pull request head changed during retarget.", "number": pr_number}
        )
    # The diff is relative to the base, so a new base can bring in other files.
    enforce_composer_only_files()

pr_data = wait_for_mergeable(api, int(pr_number))
mergeable_state = pr_data.get("mergeable_state")
mergeable_flag = pr_data.get("mergeable")
capture_pr_metadata(pr_data)

# Everything below is evaluated against the head and base checked above; a
# PR that moved meanwhile is left for the next run to evaluate from scratch.
if head_changed(pr_data):
    finalize({"result": "skipped", "reason": "Pull request head changed during evaluation.", "number": pr_number})
moved_base = base_problem(pr_data)
if moved_base:
    log("warning", f"Refusing to merge PR #{pr_number}: {moved_base}")
    finalize({"result": "blocked", "reason": moved_base, "number": pr_number})

if mergeable_flag is False:
    reason = f"Pull request mergeable_state='{mergeable_state}'" if mergeable_state else "Pull request not mergeable"
    log("warning", reason)
    issue_number = ensure_conflict_issue(
        api,
        repo,
        int(pr_number),
        reason,
        test_mode=bool(test_mode),
    )
    result_payload: Dict[str, Any] = {
        "result": "skipped",
        "reason": reason,
        "number": pr_number,
    }
    if issue_number:
        result_payload["conflict_issue"] = issue_number
        summary_state["conflict_issue"] = issue_number
    finalize(result_payload)

if isinstance(mergeable_state, str) and mergeable_state.lower() in {"blocked", "draft"}:
    reason = f"Pull request mergeable_state='{mergeable_state}'"
    log("warning", reason)
    finalize({"result": "skipped", "reason": reason, "number": pr_number})

if not isinstance(head_sha, str) or not head_sha:
    log("error", "Unable to determine head commit SHA for pull request.")
    finalize(
        {"result": "skipped", "reason": "Missing head commit SHA.", "number": pr_number}
    )

# The Sentinel run records its audit verification for the exact head SHA it
# checked (src/verification.py); a failed, missing or stale record blocks.
unverified = verification_refusal(pr_data.get("body"), head_sha)
if unverified:
    log("warning", f"Refusing to merge PR #{pr_number}: {unverified}")
    finalize({"result": "blocked", "reason": unverified, "number": pr_number})

if required_checks:
    group("Required Check Evaluation")
    try:
        checks_ok, summaries, check_details = evaluate_required_checks(
            api, head_sha, required_checks
        )
        summary_state["checks"] = check_details
        for summary in summaries:
            level = "notice" if "->" in summary and "missing" not in summary.lower() else "warning"
            log(level, summary)
        if not checks_ok:
            endgroup()
            finalize(
                {
                    "result": "skipped",
                    "reason": "Required checks not successful.",
                    "number": pr_number,
                }
            )
    except GitHubError as exc:
        log("error", f"Failed to evaluate required checks: {exc}")
        endgroup()
        finalize(
            {
                "result": "skipped",
                "reason": "Failed to evaluate required checks.",
                "number": pr_number,
            }
        )
    endgroup()
else:
    group("Check Evaluation (all checks on head commit)")
    try:
        checks_ok, check_details, problems = evaluate_all_checks(api, head_sha)
    except GitHubError as exc:
        log("error", f"Failed to evaluate checks: {exc}")
        endgroup()
        finalize(
            {"result": "skipped", "reason": "Failed to evaluate checks.", "number": pr_number}
        )
    summary_state["checks"] = check_details
    for problem in problems:
        log("warning", problem)
    endgroup()
    if not checks_ok:
        finalize(
            {
                "result": "skipped",
                "reason": "Checks on head commit are not all successful: " + "; ".join(problems[:3]),
                "number": pr_number,
            }
        )

# A Sentinel run may have withdrawn the verification while checks were
# evaluated (the head SHA stays the same), so re-read the PR just before
# merging and apply the head, base and verification gates again.
try:
    latest = api.get_pull(int(pr_number))
except GitHubError as exc:
    log("warning", f"Failed to re-read pull request before merging: {exc}")
    finalize({"result": "skipped", "reason": "Failed to re-read pull request before merging.", "number": pr_number})
if head_changed(latest):
    finalize({"result": "skipped", "reason": "Pull request head changed during evaluation.", "number": pr_number})
latest_problem = base_problem(latest) or verification_refusal(latest.get("body"), head_sha)
if latest_problem:
    log("warning", f"Refusing to merge PR #{pr_number}: {latest_problem}")
    finalize({"result": "blocked", "reason": latest_problem, "number": pr_number})

group("Merge Attempt")
try:
    merge_response = api.merge_pull(int(pr_number), merge_method, sha=head_sha)
    merged = merge_response.get("merged")
    sha = merge_response.get("sha") or hashed_merge_sha(repo, run_id, int(pr_number), head_ref)
    if merged:
        log("notice", f"Merged PR #{pr_number} using method '{merge_method}' -> {sha}")
        result = {
            "result": "merged",
            "merge_sha": sha,
            "method": merge_method,
            "number": pr_number,
            "url": html_url,
        }
        finalize(result)
    else:
        message = merge_response.get("message") or "Merge API returned without merging."
        log("warning", message)
        finalize({"result": "skipped", "reason": message, "number": pr_number})
except GitHubError as exc:
    detail = exc.payload.get("message") if isinstance(exc.payload, dict) else str(exc)
    log("warning", f"Merge attempt failed: {detail}")
    finalize({"result": "skipped", "reason": detail, "number": pr_number})
finally:
    endgroup()
PY
