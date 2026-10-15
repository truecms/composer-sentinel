"""Safety gates for the Composer Sentinel automerge entrypoint.

These helpers decide whether a pull request is the Sentinel durable PR and
whether it is safe to merge. They take a GitHub API client exposing the small
surface used below so they can be unit tested with a fake client.
"""

from typing import Any, Dict, Iterable, List, Optional, Tuple

ALLOWED_CHANGED_FILES = frozenset({"composer.json", "composer.lock"})
SUCCESS_CHECK_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
GITHUB_ACTIONS_BOT = "github-actions[bot]"


def _lower(value: Any) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def head_repo_full_name(pull: Dict[str, Any]) -> Optional[str]:
    head = pull.get("head") if isinstance(pull, dict) else None
    if not isinstance(head, dict):
        return None
    repo = head.get("repo")
    if not isinstance(repo, dict):
        return None
    name = repo.get("full_name")
    return name if isinstance(name, str) else None


def pull_author(pull: Dict[str, Any]) -> Optional[str]:
    user = pull.get("user") if isinstance(pull, dict) else None
    if isinstance(user, dict) and isinstance(user.get("login"), str):
        return user["login"]
    return None


def validate_pull_identity(
    pull: Dict[str, Any],
    repo: str,
    branch_candidates: Iterable[str],
    sentinel_actor: str,
) -> Optional[str]:
    """Return a refusal reason, or None when the PR is the Sentinel durable PR."""
    head_raw = pull.get("head")
    head: Dict[str, Any] = head_raw if isinstance(head_raw, dict) else {}
    head_ref = head.get("ref")
    candidates = [c for c in branch_candidates if isinstance(c, str) and c]
    if not candidates:
        return "No durable branch candidates configured"
    if head_ref not in candidates:
        return f"Head branch '{head_ref}' is not a Sentinel durable branch"
    if _lower(head_repo_full_name(pull)) != _lower(repo):
        return f"Head repository '{head_repo_full_name(pull)}' does not match '{repo}'"
    if not _lower(sentinel_actor):
        return "Sentinel actor is not configured"
    author = pull_author(pull)
    if _lower(author) != _lower(sentinel_actor):
        return f"Pull request author '{author}' is not the Sentinel actor '{sentinel_actor}'"
    return None


def select_durable_pull(
    api: Any,
    repo: str,
    branch_candidates: Iterable[str],
) -> Optional[Dict[str, Any]]:
    """Find an open PR whose head is exactly a durable branch in the same repo."""
    owner = repo.split("/", 1)[0]
    for candidate in branch_candidates:
        if not isinstance(candidate, str) or not candidate:
            continue
        pulls = api.list_open_pulls(head=f"{owner}:{candidate}", per_page=100, max_pages=1)
        for pull in pulls or []:
            head_raw = pull.get("head")
            head: Dict[str, Any] = head_raw if isinstance(head_raw, dict) else {}
            if head.get("ref") != candidate:
                continue
            if _lower(head_repo_full_name(pull)) != _lower(repo):
                continue
            return pull
    return None


def resolve_sentinel_actor(
    configured: Optional[str],
    api: Any,
    token_source: Optional[str],
) -> Tuple[Optional[str], str]:
    """Return (actor login, how it was resolved)."""
    if isinstance(configured, str) and configured.strip():
        return configured.strip(), "configured"
    try:
        user = api.get_authenticated_user()
    except Exception:  # noqa: BLE001 - any API failure falls through
        user = None
    if isinstance(user, dict) and isinstance(user.get("login"), str) and user["login"].strip():
        return user["login"].strip(), "token user"
    if token_source == "GITHUB_TOKEN":
        # Installation tokens cannot call GET /user; PRs they open are authored
        # by the github-actions bot.
        return GITHUB_ACTIONS_BOT, "GITHUB_TOKEN default"
    return None, "unresolved"


def validate_changed_files(files: List[Dict[str, Any]], truncated: bool) -> Optional[str]:
    """Return a refusal reason unless only composer.json/composer.lock changed."""
    if truncated:
        return "Changed file list is too large to verify"
    if not files:
        return "Pull request has no changed files"
    disallowed: List[str] = []
    for entry in files:
        names = [entry.get("filename"), entry.get("previous_filename")]
        for name in names:
            if name is None:
                continue
            if name not in ALLOWED_CHANGED_FILES and name not in disallowed:
                disallowed.append(str(name))
    if disallowed:
        shown = ", ".join(disallowed[:5])
        more = f" (+{len(disallowed) - 5} more)" if len(disallowed) > 5 else ""
        return f"Pull request changes files other than composer.json/composer.lock: {shown}{more}"
    return None


def evaluate_all_checks(api: Any, sha: str) -> Tuple[bool, List[Dict[str, str]], List[str]]:
    """Require combined status success (when statuses exist) and all check runs green.

    When the commit reports no statuses and no check runs at all, it passes.

    Returns (ok, details, problems).
    """
    details: List[Dict[str, str]] = []
    problems: List[str] = []

    status = api.get_commit_status(sha) or {}
    statuses = status.get("statuses") or []
    for entry in statuses:
        context = entry.get("context")
        state = entry.get("state") or "unknown"
        if isinstance(context, str):
            details.append({"name": context, "state": str(state), "source": "status"})
    if statuses:
        combined = _lower(status.get("state"))
        if combined != "success":
            problems.append(f"Combined commit status is '{combined or 'unknown'}'")

    runs = api.list_check_runs(sha)
    for run in runs:
        name = run.get("name") or f"check-run {run.get('id')}"
        run_status = _lower(run.get("status"))
        conclusion = _lower(run.get("conclusion"))
        outcome = conclusion or run_status or "unknown"
        details.append({"name": str(name), "state": outcome, "source": "check-run"})
        if run_status != "completed":
            problems.append(f"Check run '{name}' is {run_status or 'unknown'}")
        elif conclusion not in SUCCESS_CHECK_CONCLUSIONS:
            problems.append(f"Check run '{name}' concluded '{conclusion or 'unknown'}'")

    # A head commit with no statuses and no check runs (repository without CI)
    # is allowed through; anything reported must be green.
    return not problems, details, problems
