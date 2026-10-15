import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SRC_DIR = Path(__file__).resolve().parents[2] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from automerge_guard import (  # noqa: E402
    GITHUB_ACTIONS_BOT,
    evaluate_all_checks,
    resolve_sentinel_actor,
    select_durable_pull,
    validate_changed_files,
    validate_pull_identity,
)

REPO = "org/repo"
CANDIDATES = ["deps/composer-sentinel", "deps/repo"]
ACTOR = "sentinel-bot"


def make_pull(number, ref, head_repo=REPO, author=ACTOR):
    return {
        "number": number,
        "user": {"login": author},
        "head": {"ref": ref, "sha": "abc", "repo": {"full_name": head_repo}},
    }


class FakeAPI:
    def __init__(self, pulls=None, status=None, runs=None, user=None):
        self.pulls = pulls or []
        self.status = status or {"state": "pending", "statuses": []}
        self.runs = runs or []
        self.user = user
        self.head_queries: List[Optional[str]] = []

    def list_open_pulls(self, head=None, per_page=100, max_pages=5):
        self.head_queries.append(head)
        # GitHub filters by "owner:branch"; a fork owned by the same login
        # cannot exist, but a differently named fork owner would never match.
        owner, _, ref = (head or "").partition(":")
        return [
            p for p in self.pulls
            if p["head"]["ref"] == ref and p["head"]["repo"]["full_name"].split("/")[0] == owner
        ]

    def get_commit_status(self, sha):
        return self.status

    def list_check_runs(self, sha):
        return self.runs

    def get_authenticated_user(self):
        if self.user is None:
            raise RuntimeError("403")
        return self.user


# --- PR selection -----------------------------------------------------------

def test_selects_exact_durable_branch():
    api = FakeAPI(pulls=[make_pull(1, "deps/composer-sentinel")])
    assert select_durable_pull(api, REPO, CANDIDATES)["number"] == 1


def test_selects_legacy_branch():
    api = FakeAPI(pulls=[make_pull(2, "deps/repo")])
    assert select_durable_pull(api, REPO, CANDIDATES)["number"] == 2


def test_no_prefix_fallback_for_other_deps_branches():
    api = FakeAPI(pulls=[make_pull(3, "deps/drupal_core_10.3.1"), make_pull(4, "deps/anything")])
    assert select_durable_pull(api, REPO, CANDIDATES) is None
    assert all(q in {"org:deps/composer-sentinel", "org:deps/repo"} for q in api.head_queries)


def test_fork_pr_with_durable_branch_name_is_never_selected():
    # Simulate an API that ignores the owner filter and returns a fork PR.
    fork = make_pull(5, "deps/composer-sentinel", head_repo="org-fork/repo")

    class LooseAPI(FakeAPI):
        def list_open_pulls(self, head=None, per_page=100, max_pages=5):
            return [fork]

    assert select_durable_pull(LooseAPI(), REPO, CANDIDATES) is None


# --- Identity ---------------------------------------------------------------

def test_identity_accepts_sentinel_pr():
    assert validate_pull_identity(make_pull(1, "deps/composer-sentinel"), REPO, CANDIDATES, ACTOR) is None


def test_identity_rejects_fork_pr():
    pull = make_pull(1, "deps/composer-sentinel", head_repo="attacker/repo")
    assert "Head repository" in validate_pull_identity(pull, REPO, CANDIDATES, ACTOR)


def test_identity_rejects_human_author():
    pull = make_pull(1, "deps/composer-sentinel", author="some-human")
    assert "author" in validate_pull_identity(pull, REPO, CANDIDATES, ACTOR)


def test_identity_rejects_non_durable_branch():
    pull = make_pull(1, "deps/other")
    assert "durable branch" in validate_pull_identity(pull, REPO, CANDIDATES, ACTOR)


def test_identity_rejects_missing_actor():
    assert "actor" in validate_pull_identity(make_pull(1, "deps/composer-sentinel"), REPO, CANDIDATES, "")


# --- Actor resolution -------------------------------------------------------

def test_actor_prefers_configured_value():
    assert resolve_sentinel_actor("bot", FakeAPI(user={"login": "x"}), "GITHUB_TOKEN") == ("bot", "configured")


def test_actor_defaults_to_token_user():
    assert resolve_sentinel_actor(None, FakeAPI(user={"login": "pat-owner"}), "COMPOSER_SENTINEL_TOKEN")[0] == "pat-owner"


def test_actor_github_token_falls_back_to_actions_bot():
    assert resolve_sentinel_actor(None, FakeAPI(), "GITHUB_TOKEN")[0] == GITHUB_ACTIONS_BOT


def test_actor_unresolved_for_unknown_token():
    assert resolve_sentinel_actor(None, FakeAPI(), "COMPOSER_SENTINEL_TOKEN")[0] is None


# --- Changed files ----------------------------------------------------------

def test_files_composer_only_ok():
    files = [{"filename": "composer.json"}, {"filename": "composer.lock"}]
    assert validate_changed_files(files, False) is None


def test_files_non_composer_change_rejected():
    files = [{"filename": "composer.lock"}, {"filename": ".github/workflows/ci.yml"}]
    assert ".github/workflows/ci.yml" in validate_changed_files(files, False)


def test_files_nested_composer_rejected():
    assert validate_changed_files([{"filename": "web/composer.json"}], False) is not None


def test_files_rename_from_other_path_rejected():
    files = [{"filename": "composer.json", "previous_filename": "evil.php", "status": "renamed"}]
    assert "evil.php" in validate_changed_files(files, False)


def test_files_truncated_or_empty_rejected():
    assert validate_changed_files([{"filename": "composer.lock"}], True) is not None
    assert validate_changed_files([], False) is not None


# --- Checks -----------------------------------------------------------------

def run(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


def test_checks_all_green():
    api = FakeAPI(status={"state": "success", "statuses": [{"context": "ci", "state": "success"}]},
                  runs=[run("tests"), run("lint", conclusion="skipped")])
    ok, _, problems = evaluate_all_checks(api, "abc")
    assert ok, problems


def test_checks_runs_only_green_without_statuses():
    ok, _, _ = evaluate_all_checks(FakeAPI(runs=[run("tests")]), "abc")
    assert ok


def test_checks_failing_run_blocks():
    ok, _, problems = evaluate_all_checks(FakeAPI(runs=[run("tests"), run("lint", conclusion="failure")]), "abc")
    assert not ok and any("lint" in p for p in problems)


def test_checks_pending_run_blocks():
    ok, _, problems = evaluate_all_checks(FakeAPI(runs=[run("tests", status="in_progress", conclusion=None)]), "abc")
    assert not ok and any("in_progress" in p for p in problems)


def test_checks_failing_status_blocks():
    api = FakeAPI(status={"state": "failure", "statuses": [{"context": "ci", "state": "failure"}]},
                  runs=[run("tests")])
    ok, _, _ = evaluate_all_checks(api, "abc")
    assert not ok


def test_checks_none_reported_passes():
    ok, details, problems = evaluate_all_checks(FakeAPI(status={"state": "pending", "statuses": []}), "abc")
    assert ok and not details and not problems
