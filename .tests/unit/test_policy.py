"""Unit tests for src/policy.py: every policy key read there has an observable effect."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import policy  # noqa: E402

NULL_SEVERITY_SCRIPT = SRC / "null_severity_issue.sh"


def _advisory(severity: str, advisory_id: str = "GHSA-x") -> dict:
    return {"advisory_id": advisory_id, "severity": severity, "cve": "", "advisory_url": ""}


class FakeClient:
    def __init__(self, existing=None, pages=None, created=None):
        self.calls = []
        self._existing = existing or []
        self._pages = pages or []
        self._created = created or {"number": 42, "html_url": "https://github.com/o/r/pull/42"}

    def request(self, method, path, *, params=None, data=None):
        self.calls.append((method, path, params, data))
        if method == "GET":
            return SimpleNamespace(data=self._existing)
        if path.endswith("/pulls"):
            return SimpleNamespace(data=self._created)
        return SimpleNamespace(data={})

    def paginate(self, path, *, params=None):
        self.calls.append(("PAGINATE", path, params, None))
        yield from self._pages


# --- mode.min_severity -------------------------------------------------------
def test_min_severity_skips_lower_advisories_but_keeps_unknown():
    advisories = {
        "vendor/low": _advisory("low"),
        "vendor/high": _advisory("high"),
        "vendor/critical": _advisory("critical"),
        "vendor/unrated": _advisory("unknown"),
    }
    kept, skipped = policy.filter_advisories(advisories, {"mode": {"min_severity": "high"}})

    assert sorted(kept) == ["vendor/critical", "vendor/high", "vendor/unrated"]
    assert [(s["package"], s["reason"]) for s in skipped] == [("vendor/low", "below-min-severity")]
    assert "mode.min_severity 'high'" in skipped[0]["justification"]


def test_min_severity_unknown_or_unset_keeps_everything():
    advisories = {"vendor/low": _advisory("low")}
    for value in ({}, {"mode": {"min_severity": "unknown"}}):
        kept, skipped = policy.filter_advisories(advisories, value)
        assert list(kept) == ["vendor/low"] and skipped == []


# --- filters.exclude_packages / filters.only_packages ------------------------
def test_exclude_packages_supports_exact_names_and_globs():
    advisories = {
        "drupal/core": _advisory("high"),
        "drupal/token": _advisory("high"),
        "symfony/http-foundation": _advisory("high"),
    }
    kept, skipped = policy.filter_advisories(
        advisories, {"filters": {"exclude_packages": ["drupal/*"]}}
    )
    assert list(kept) == ["symfony/http-foundation"]
    assert {s["reason"] for s in skipped} == {"excluded-package"}


def test_only_packages_restricts_remediation():
    advisories = {"vendor/a": _advisory("high"), "vendor/b": _advisory("high")}
    kept, skipped = policy.filter_advisories(advisories, {"filters": {"only_packages": ["Vendor/A"]}})
    assert list(kept) == ["vendor/a"]
    assert skipped[0]["package"] == "vendor/b"
    assert skipped[0]["reason"] == "not-in-only-packages"


# --- mode.strategy / mode.abandoned ------------------------------------------
def test_strategy_and_abandoned_defaults_and_values():
    assert policy.strategy({}) == "require"
    assert policy.strategy({"mode": {"strategy": "update"}}) == "update"
    assert policy.abandoned_mode({}) == "report"
    assert policy.abandoned_mode({"mode": {"abandoned": "fail"}}) == "fail"


# --- pr.title / pr.labels / pr.draft -----------------------------------------
def test_pr_settings_defaults():
    assert policy.pr_settings({}) == {"title": None, "labels": [], "draft": False}


def test_ensure_pr_applies_title_draft_and_labels():
    client = FakeClient()
    settings = policy.pr_settings(
        {"pr": {"title": "sec: nightly", "labels": ["security", "automated"], "draft": True}}
    )
    pr = policy.ensure_pr(
        client,
        "o/r",
        "o",
        "deps/x",
        "main",
        title=settings["title"],
        labels=settings["labels"],
        draft=settings["draft"],
    )

    assert pr["number"] == 42
    create = next(call for call in client.calls if call[0] == "POST" and call[1].endswith("/pulls"))
    assert create[3]["title"] == "sec: nightly"
    assert create[3]["draft"] is True
    label_call = next(call for call in client.calls if call[1] == "/repos/o/r/issues/42/labels")
    assert label_call[3] == {"labels": ["security", "automated"]}


def test_ensure_pr_without_policy_creates_ready_unlabelled_pr():
    client = FakeClient()
    policy.ensure_pr(client, "o/r", "o", "deps/x", "main", title="sec: a -> 1")
    create = next(call for call in client.calls if call[0] == "POST")
    assert "draft" not in create[3]
    assert not any("labels" in call[1] for call in client.calls)


def test_ensure_pr_returns_existing_pr_untouched():
    client = FakeClient(existing=[{"number": 7}])
    assert policy.ensure_pr(client, "o/r", "o", "deps/x", "main", labels=["x"])["number"] == 7
    assert [call[0] for call in client.calls] == ["GET"]


# --- unknown_severity.* -------------------------------------------------------
UNKNOWN = [{"package": "vendor/legacy", "advisory_id": "GHSA-1", "recommended": "manual"}]


def test_unknown_severity_create_issue_false_disables_issue_request():
    settings = policy.unknown_severity_settings({"unknown_severity": {"create_issue": False}})
    assert settings["create_issue"] is False
    assert policy.build_unknown_issue_request(settings, UNKNOWN, run_id="1") is None


def test_unknown_severity_labels_assignees_owner_reach_rendered_issue(tmp_path):
    settings = policy.unknown_severity_settings(
        {
            "unknown_severity": {
                "labels": ["team:secops"],
                "assignees": ["alice"],
                "owner": "@secops",
            }
        }
    )
    assert settings["create_issue"] is True
    request = policy.build_unknown_issue_request(
        settings, UNKNOWN, run_id="99", durable_pr={"url": "https://github.com/o/r/pull/3"}
    )
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")

    result = subprocess.run(
        [str(NULL_SEVERITY_SCRIPT), "render", "--request", str(request_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    rendered = json.loads(result.stdout)
    assert "team:secops" in rendered["labels"]
    assert policy.UNKNOWN_SEVERITY_TRACKING_LABEL in rendered["labels"]
    assert rendered["assignees"] == ["alice"]
    assert "Required Owner: @secops" in rendered["body"]


# --- renovate_guard.* ---------------------------------------------------------
def test_renovate_guard_mode_precedence():
    configured = {"renovate_guard": {"mode": "block"}}
    assert policy.renovate_guard_settings({})["mode"] == "warn"
    assert policy.renovate_guard_settings(configured)["mode"] == "block"
    assert policy.renovate_guard_settings(configured, "")["mode"] == "block"
    assert policy.renovate_guard_settings(configured, "off")["mode"] == "off"


def test_collect_renovate_signals_matches_labels_and_branch_prefixes():
    pages = [
        [
            {"number": 1, "title": "by label", "head": {"ref": "feature/x"}, "labels": [{"name": "deps-bot"}]},
            {"number": 2, "title": "by prefix", "head": {"ref": "bot/update-a"}, "labels": []},
            {"number": 3, "title": "unrelated", "head": {"ref": "renovate/ignored"}, "labels": [{"name": "renovate"}]},
        ]
    ]
    client = FakeClient(pages=pages)
    settings = policy.renovate_guard_settings(
        {"renovate_guard": {"labels_to_detect": ["deps-bot"], "branch_prefixes": ["bot/"]}}
    )

    signals = policy.collect_renovate_signals(
        client,
        "o/r",
        labels_to_detect=settings["labels_to_detect"],
        branch_prefixes=settings["branch_prefixes"],
    )

    assert [pr["number"] for pr in signals["open_prs"]] == [1, 2]
    assert client.calls[0][2]["state"] == "open"


def test_collect_renovate_signals_defaults_detect_renovate():
    pages = [[{"number": 5, "head": {"ref": "renovate/foo"}, "labels": []}]]
    settings = policy.renovate_guard_settings({})
    signals = policy.collect_renovate_signals(
        FakeClient(pages=pages),
        "o/r",
        labels_to_detect=settings["labels_to_detect"],
        branch_prefixes=settings["branch_prefixes"],
    )
    assert [pr["number"] for pr in signals["open_prs"]] == [5]


def test_min_severity_considers_every_advisory_of_a_package():
    advisories = {"vendor/a": {"advisory_id": "A-1", "severity": "low"}}
    settings = {"mode": {"min_severity": "high"}}

    kept, skipped = policy.filter_advisories(advisories, settings, {"vendor/a": ["low", "critical"]})
    assert list(kept) == ["vendor/a"] and skipped == []

    kept, skipped = policy.filter_advisories(advisories, settings, {"vendor/a": ["low", "medium"]})
    assert kept == {} and "Highest severity 'medium'" in skipped[0]["justification"]


def test_min_severity_prefers_nested_advisories_list():
    advisories = {
        "vendor/a": {
            "advisory_id": "A-1",
            "severity": "low",
            "advisories": [{"severity": "low"}, {"severity": "critical"}],
        }
    }
    kept, _ = policy.filter_advisories(advisories, {"mode": {"min_severity": "high"}})
    assert list(kept) == ["vendor/a"]
