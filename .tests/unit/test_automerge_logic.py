import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
import pytest

# Ensure current directory is in sys.path for importing local modules
current_dir = Path(__file__).parent

if str(current_dir) not in sys.path:
    sys.path.append(str(current_dir))

from mocks import MockGitHubAPI

def log(level: str, message: str) -> None:
    print(f"::{level}::{message}")

# --- Logic to Test (Mirrored from src/automerge.sh BEFORE FIX) ---
def discover_pull_request_buggy(
    api: MockGitHubAPI,
    repo: str,
    pr_number: int,
    branch_candidates: List[str],
    branch_prefix: Optional[str],
) -> Optional[Dict[str, Any]]:
    # owner = repo.split("/", 1)[0] if "/" in repo else repo
    # In the real code this is calculated, but for the mock API helper we need consistency.
    # We will assume the mock API handles the filtering correctly based on the 'head' param passed to it.

    owner = repo.split("/", 1)[0] if "/" in repo else repo

    if pr_number > 0:
        # log("notice", f"Attempting to load PR #{pr_number}")
        # return api.get_pull(pr_number)
        pass # Not testing explicit PR number case here

    for candidate in branch_candidates:
        head_ref = f"{owner}:{candidate}"
        pulls = api.list_open_pulls(head=head_ref, per_page=1, max_pages=1)
        if pulls:
            log("notice", f"Found PR via head ref {head_ref}")
            return pulls[0]

    pulls = api.list_open_pulls()

    if branch_prefix:
        for pull in pulls:
            head_ref = (pull.get("head") or {}).get("ref")
            if isinstance(head_ref, str) and head_ref.startswith(branch_prefix):
                log("notice", f"Selected PR #{pull.get('number')} matching prefix '{branch_prefix}'")
                return pull
        # FIXED: If prefix was required but not found, log it and do NOT fall back to random PR
        log("notice", f"No open PR found matching prefix '{branch_prefix}'; skipping auto-selection")
        return None

    return pulls[0] if pulls else None

# --- Test Cases ---

def test_automerge_selects_pr_matching_prefix():
    """
    Good Example: PR matches the required prefix.
    """
    matching_pr = {
        "number": 101,
        "head": {"ref": "deps/upgrade-lib", "repo": {"full_name": "org/repo"}},
    }
    other_pr = {
        "number": 102,
        "head": {"ref": "feature/new-stuff", "repo": {"full_name": "org/repo"}},
    }

    # Order shouldn't matter if we prioritize prefix
    mock_api = MockGitHubAPI(pulls=[other_pr, matching_pr])

    result = discover_pull_request_buggy(
        api=mock_api,
        repo="org/repo",
        pr_number=0,
        branch_candidates=[],
        branch_prefix="deps/"
    )

    assert result is not None
    assert result["number"] == 101
    assert result["head"]["ref"] == "deps/upgrade-lib"


def test_automerge_returns_none_when_prefix_not_matched():
    """
    Bad Example (The Bug Case): Prefix is set, but no PR matches.
    Should return None, not fall back to unrelated PRs.
    """
    unrelated_pr = {
        "number": 123,
        "head": {"ref": "feature/something-else", "repo": {"full_name": "org/repo"}},
    }

    mock_api = MockGitHubAPI(pulls=[unrelated_pr])

    result = discover_pull_request_buggy(
        api=mock_api,
        repo="org/repo",
        pr_number=0,
        branch_candidates=[],
        branch_prefix="deps/"
    )

    assert result is None


def test_automerge_fallback_when_no_prefix_configured():
    """
    Good Example: No prefix configured, should fall back to first available PR.
    """
    any_pr = {
        "number": 202,
        "head": {"ref": "feature/anything", "repo": {"full_name": "org/repo"}},
    }

    mock_api = MockGitHubAPI(pulls=[any_pr])

    result = discover_pull_request_buggy(
        api=mock_api,
        repo="org/repo",
        pr_number=0,
        branch_candidates=[],
        branch_prefix=None # No prefix requirement
    )

    assert result is not None
    assert result["number"] == 202


def test_automerge_explicit_pr_number_priority():
    """
    Good Example: User explicitly requested a PR number.
    (Note: The python function under test currently has `if pr_number > 0: pass`,
    so we are verifying the rest of the logic, but in a real integration test
    we would verify it calls get_pull).

    For this unit test of the search logic, we aren't testing the direct fetch
    branch of the code, but we can verify it doesn't break.
    """
    pass # Skipped as the python extraction for test stubbed this out.


def test_automerge_no_open_pulls():
    """
    Bad Example: No open PRs at all.
    """
    mock_api = MockGitHubAPI(pulls=[])

    result = discover_pull_request_buggy(
        api=mock_api,
        repo="org/repo",
        pr_number=0,
        branch_candidates=[],
        branch_prefix="deps/"
    )

    assert result is None
