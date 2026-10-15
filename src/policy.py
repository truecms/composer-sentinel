"""Policy accessors shared by the Composer Sentinel entrypoints.

Every helper accepts the parsed policy mapping (possibly empty) and returns a
normalised value with the documented default, so callers never need to repeat
type checks. GitHub-facing helpers take a duck-typed client exposing
``request(method, path, params=..., data=...)`` and ``paginate(path, params=...)``
(see ``render_pr.GitHubClient``).
"""

from __future__ import annotations

import fnmatch
import sys
from typing import Any, Dict, Iterable, List, Optional, Tuple

SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
DEFAULT_RENOVATE_MODE = "warn"
DEFAULT_RENOVATE_LABELS = ["renovate"]
DEFAULT_RENOVATE_BRANCH_PREFIXES = ["renovate/"]
UNKNOWN_SEVERITY_TRACKING_LABEL = "composer-sentinel:unknown-severity"


def _section(policy: Any, name: str) -> Dict[str, Any]:
    if isinstance(policy, dict):
        value = policy.get(name)
        if isinstance(value, dict):
            return value
    return {}


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    out: List[str] = []
    for item in value:
        if isinstance(item, str) and item.strip() and item.strip() not in out:
            out.append(item.strip())
    return out


def _warn(message: str) -> None:
    print(f"::warning::{message}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# mode.*
# ---------------------------------------------------------------------------
def min_severity(policy: Any) -> Optional[str]:
    value = _section(policy, "mode").get("min_severity")
    if isinstance(value, str) and value.strip().lower() in SEVERITY_RANK:
        return value.strip().lower()
    # "unknown" (or unset) means act on every advisory.
    return None


def severity_meets_threshold(severity: Any, threshold: Optional[str]) -> bool:
    """Return True when an advisory severity is at or above the threshold.

    Advisories whose severity is unknown cannot be ranked, so they always pass
    (they are escalated separately rather than silently dropped).
    """
    if not threshold:
        return True
    rank = SEVERITY_RANK.get(str(severity or "").strip().lower())
    if rank is None:
        return True
    return rank >= SEVERITY_RANK[threshold]


def strategy(policy: Any) -> str:
    value = _section(policy, "mode").get("strategy")
    if isinstance(value, str) and value.strip().lower() == "update":
        return "update"
    return "require"


def abandoned_mode(policy: Any) -> str:
    value = _section(policy, "mode").get("abandoned")
    if isinstance(value, str) and value.strip().lower() in {"ignore", "report", "fail"}:
        return value.strip().lower()
    return "report"


# ---------------------------------------------------------------------------
# filters.*
# ---------------------------------------------------------------------------
def package_filters(policy: Any) -> Tuple[List[str], List[str]]:
    filters = _section(policy, "filters")
    return _string_list(filters.get("exclude_packages")), _string_list(filters.get("only_packages"))


def matches_any(package: str, patterns: Iterable[str]) -> bool:
    name = (package or "").strip().lower()
    return any(fnmatch.fnmatchcase(name, pattern.strip().lower()) for pattern in patterns)


def package_severities(
    package: str,
    advisory: Dict[str, Any],
    severities: Optional[Dict[str, List[str]]] = None,
) -> List[str]:
    """Return the severities of every advisory reported for ``package``.

    Prefers a per-package ``advisories`` list on the entry when present, then
    the raw audit severities, then the entry's own (single) severity.
    """
    nested = advisory.get("advisories")
    if isinstance(nested, list):
        values = [str(item.get("severity") or "unknown") for item in nested if isinstance(item, dict)]
        if values:
            return values
    if severities and severities.get(package):
        return list(severities[package])
    return [str(advisory.get("severity") or "unknown")]


def highest_severity(values: Iterable[Any]) -> str:
    """Return the highest ranked severity, or ``unknown`` when none rank."""
    best = "unknown"
    for value in values:
        name = str(value or "").strip().lower()
        if SEVERITY_RANK.get(name, 0) > SEVERITY_RANK.get(best, 0):
            best = name
    return best


def filter_advisories(
    advisories: Dict[str, Dict[str, Any]],
    policy: Any,
    severities: Optional[Dict[str, List[str]]] = None,
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Split advisories into (kept, skipped) according to policy filters.

    ``mode.min_severity`` is checked against every advisory of a package (see
    ``package_severities``): the package is kept when any advisory meets the
    threshold or cannot be ranked.

    Skipped entries use the same shape as other skipped advisories so they are
    rendered in the "Policy Exclusions" sections.
    """
    threshold = min_severity(policy)
    exclude, only = package_filters(policy)
    kept: Dict[str, Dict[str, Any]] = {}
    skipped: List[Dict[str, Any]] = []
    for package, advisory in advisories.items():
        reason = None
        justification = ""
        if exclude and matches_any(package, exclude):
            reason = "excluded-package"
            justification = "Matched filters.exclude_packages"
        elif only and not matches_any(package, only):
            reason = "not-in-only-packages"
            justification = "Not listed in filters.only_packages"
        elif threshold and not any(
            severity_meets_threshold(value, threshold)
            for value in package_severities(package, advisory, severities)
        ):
            reason = "below-min-severity"
            highest = highest_severity(package_severities(package, advisory, severities))
            justification = (
                f"Highest severity '{highest}' is below mode.min_severity '{threshold}'"
            )
        if reason is None:
            kept[package] = advisory
            continue
        skipped.append(
            {
                "package": package,
                "advisory_id": advisory.get("advisory_id", ""),
                "cve": advisory.get("cve") or "",
                "advisory_url": advisory.get("advisory_url") or "",
                "reported_at": advisory.get("reported_at") or "",
                "severity": advisory.get("severity", "unknown"),
                "drupal_risk": advisory.get("drupal_risk") or "",
                "reason": reason,
                "justification": justification,
            }
        )
    return kept, skipped


# ---------------------------------------------------------------------------
# pr.*
# ---------------------------------------------------------------------------
def pr_settings(policy: Any) -> Dict[str, Any]:
    pr = _section(policy, "pr")
    title = pr.get("title")
    return {
        "title": title.strip() if isinstance(title, str) and title.strip() else None,
        "labels": _string_list(pr.get("labels")),
        "draft": pr.get("draft") is True,
    }


def ensure_pr(
    client: Any,
    repo: str,
    owner: str,
    branch: str,
    base: str,
    *,
    title: Optional[str] = None,
    body: Optional[str] = None,
    labels: Optional[List[str]] = None,
    draft: bool = False,
) -> Dict[str, Any]:
    """Return the open PR for ``branch`` or create it, applying labels/draft."""
    response = client.request(
        "GET",
        f"/repos/{repo}/pulls",
        params={"head": f"{owner}:{branch}", "state": "open"},
    )
    pulls = response.data or []
    if pulls:
        return pulls[0]
    data: Dict[str, Any] = {
        "title": title or "chore: composer security updates",
        "head": branch,
        "base": base,
        "body": body or "Automated Composer Sentinel security updates.",
    }
    if draft:
        data["draft"] = True
    pr = client.request("POST", f"/repos/{repo}/pulls", data=data).data or {}
    number = pr.get("number")
    if labels and number:
        try:
            client.request(
                "POST",
                f"/repos/{repo}/issues/{number}/labels",
                data={"labels": list(labels)},
            )
        except Exception as exc:  # pragma: no cover - network failure path
            _warn(f"Failed to apply labels to PR #{number}: {exc}")
    return pr


# ---------------------------------------------------------------------------
# unknown_severity.*
# ---------------------------------------------------------------------------
def unknown_severity_settings(policy: Any) -> Dict[str, Any]:
    section = _section(policy, "unknown_severity")
    owner = section.get("owner")
    return {
        "create_issue": section.get("create_issue") is not False,
        "labels": _string_list(section.get("labels")),
        "assignees": _string_list(section.get("assignees")),
        "owner": owner.strip() if isinstance(owner, str) and owner.strip() else None,
    }


def build_unknown_issue_request(
    settings: Dict[str, Any],
    unknown_entries: List[Dict[str, Any]],
    *,
    run_id: str,
    timestamp: Optional[str] = None,
    durable_pr: Optional[Dict[str, Any]] = None,
    action_url: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Build the request consumed by ``null_severity_issue.sh render|sync``.

    Returns None when there is nothing to escalate or the policy disables
    issue creation (``unknown_severity.create_issue: false``).
    """
    if not unknown_entries or not settings.get("create_issue", True):
        return None
    policy_block: Dict[str, Any] = {
        "labels": list(settings.get("labels") or []),
        "assignees": list(settings.get("assignees") or []),
    }
    if settings.get("owner"):
        policy_block["owner"] = settings["owner"]
    return {
        "run_id": run_id,
        "timestamp": timestamp,
        "packages": list(unknown_entries),
        "policy": {"unknown_severity": policy_block},
        "durable_pr": dict(durable_pr or {}),
        "action_url": action_url,
    }


# ---------------------------------------------------------------------------
# renovate_guard.*
# ---------------------------------------------------------------------------
def renovate_guard_settings(policy: Any, input_mode: Optional[str] = None) -> Dict[str, Any]:
    """Resolve guard settings; a non-empty action input overrides the policy mode."""
    section = _section(policy, "renovate_guard")
    mode = None
    candidate = (input_mode or "").strip().lower()
    if candidate in {"off", "warn", "block"}:
        mode = candidate
    elif candidate:
        _warn(f"Ignoring invalid renovate-guard-mode input '{input_mode}'")
    if mode is None:
        policy_mode = section.get("mode")
        if isinstance(policy_mode, str) and policy_mode.strip().lower() in {"off", "warn", "block"}:
            mode = policy_mode.strip().lower()
    labels = section.get("labels_to_detect")
    prefixes = section.get("branch_prefixes")
    return {
        "mode": mode or DEFAULT_RENOVATE_MODE,
        "labels_to_detect": _string_list(labels) if isinstance(labels, list) else list(DEFAULT_RENOVATE_LABELS),
        "branch_prefixes": _string_list(prefixes) if isinstance(prefixes, list) else list(DEFAULT_RENOVATE_BRANCH_PREFIXES),
    }


def collect_renovate_signals(
    client: Any,
    repo: str,
    *,
    labels_to_detect: Iterable[str],
    branch_prefixes: Iterable[str],
) -> Dict[str, Any]:
    """Return ``{"open_prs": [...]}`` for open PRs matching labels or branch prefixes."""
    wanted_labels = {label.lower() for label in labels_to_detect}
    prefixes = [prefix for prefix in branch_prefixes if prefix]
    open_prs: List[Dict[str, Any]] = []
    for page in client.paginate(f"/repos/{repo}/pulls", params={"state": "open", "per_page": 100}):
        for pr in page:
            if not isinstance(pr, dict):
                continue
            head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
            branch = str(head.get("ref") or "")
            pr_labels = [
                str(label.get("name"))
                for label in pr.get("labels") or []
                if isinstance(label, dict) and label.get("name")
            ]
            label_hit = any(label.lower() in wanted_labels for label in pr_labels)
            prefix_hit = any(branch.startswith(prefix) for prefix in prefixes)
            if label_hit or prefix_hit:
                open_prs.append(
                    {
                        "number": pr.get("number"),
                        "title": pr.get("title"),
                        "branch": branch,
                        "url": pr.get("html_url"),
                        "labels": pr_labels,
                    }
                )
    return {"open_prs": open_prs}


__all__ = [
    "abandoned_mode",
    "build_unknown_issue_request",
    "collect_renovate_signals",
    "ensure_pr",
    "filter_advisories",
    "highest_severity",
    "package_severities",
    "matches_any",
    "min_severity",
    "package_filters",
    "pr_settings",
    "renovate_guard_settings",
    "severity_meets_threshold",
    "strategy",
    "unknown_severity_settings",
]
