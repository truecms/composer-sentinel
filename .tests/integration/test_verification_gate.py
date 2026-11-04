"""The audit verification gate holds across separate sentinel and automerge runs (#67).

Sentinel runs against a temporary origin and a fake GitHub API (see
test_durable_pr_lifecycle.Harness); automerge then evaluates the resulting
durable PR body against a local fake API (see test_automerge_safety).
"""

import json
import os
import subprocess
import threading
from http.server import ThreadingHTTPServer

import pytest
import test_automerge_safety as automerge_fake
from test_durable_pr_lifecycle import BRANCH, SENTINEL_SUBJECT, Harness, _git, _payload

MARKER = "<!-- composer-sentinel-verification: "


class GateHarness(Harness):
    """Harness whose composer audit can be made to time out.

    ``fail_flag`` containing ``final`` lets the initial audit of a run pass and
    times out every later one; any other content times out every audit.
    Each run's Composer invocations are logged to ``calls``.
    """

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.fail_flag = tmp_path / "audit-fails"
        self.calls = tmp_path / "composer-calls.log"
        self.audit_count = tmp_path / "audit-count"
        real = self.bin_dir / "composer-real"
        (self.bin_dir / "composer").rename(real)
        wrapper = self.bin_dir / "composer"
        wrapper.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "$*" >> "{self.calls}"\n'
            f'if [[ "$1" == "audit" && -f "{self.fail_flag}" ]]; then\n'
            f'  count="$(cat "{self.audit_count}" 2>/dev/null || echo 0)"\n'
            f'  echo "$((count + 1))" > "{self.audit_count}"\n'
            f'  if [[ "$(cat "{self.fail_flag}")" != "final" || "$count" -gt 0 ]]; then\n'
            "    echo \"Command 'composer audit' timed out after 900s\" >&2; exit 124\n"
            "  fi\n"
            "fi\n"
            f'exec "{real}" "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

    def run(self):
        for path in (self.calls, self.audit_count):
            path.unlink(missing_ok=True)
        return super().run()

    def composer_calls(self) -> list:
        if not self.calls.exists():
            return []
        return [line.split(" ", 1)[0] for line in self.calls.read_text(encoding="utf-8").splitlines()]

    def fault_body_writes(self, fault, allowed: int = 0) -> None:
        """Reject (``reject``) or silently drop (``ignore``) PR body writes after ``allowed``."""
        state = self.state()
        state.update({"body_write_fault": fault, "body_writes_allowed": allowed})
        self.gh_state.write_text(json.dumps(state), encoding="utf-8")

    def plan_body_writes(self, plan: list) -> None:
        """Apply (``None``), ``reject`` or ``ignore`` each next PR body write in order."""
        state = self.state()
        state["body_write_plan"] = list(plan)
        self.gh_state.write_text(json.dumps(state), encoding="utf-8")

    def pr_body(self) -> str:
        return self.state()["pulls"][0].get("body") or ""

    def marker(self) -> dict:
        body = self.pr_body()
        assert body.count(MARKER) == 1, body
        raw = body.split(MARKER, 1)[1].split(" -->", 1)[0]
        return json.loads(raw)


def automerge(monkeypatch, tmp_path, body: str, head_sha: str) -> dict:
    monkeypatch.setattr(automerge_fake, "HEAD_SHA", head_sha)
    state = automerge_fake.FakeGitHub([automerge_fake.make_pull(body=body)])
    server = ThreadingHTTPServer(("127.0.0.1", 0), automerge_fake.make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = {
            "repo": automerge_fake.REPO,
            "run_id": "1",
            "branch_name": BRANCH,
            "branch_candidates": [BRANCH],
            "production_branch": "main",
            "pr_base": "main",
            "required_checks": [],
            "allow_merge": True,
        }
        request_path = tmp_path / "automerge-request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        env = {
            k: v for k, v in os.environ.items()
            if k not in {"AUTOMERGE_TEST_MODE", "GITHUB_STEP_SUMMARY", "GITHUB_TOKEN"}
        }
        env.update({
            "COMPOSER_SENTINEL_TOKEN": "test-token",
            "GITHUB_API_URL": f"http://127.0.0.1:{server.server_address[1]}",
        })
        result = subprocess.run(
            [str(automerge_fake.ENTRYPOINT), "automerge", "--request", str(request_path)],
            capture_output=True, text=True, env=env, timeout=60, check=False,
        )
        assert result.returncode == 0, result.stderr
        outcome = json.loads(result.stdout.strip().splitlines()[-1])
        outcome["merge_calls"] = state.merge_calls
        return outcome
    finally:
        server.shutdown()


def test_failed_verification_blocks_automerge_until_a_later_run_verifies(tmp_path, monkeypatch):
    h = GateHarness(tmp_path)

    # Run 1: remediation verified; the PR records the pushed head as passed.
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")
    first = h.run()
    assert first.returncode == 0, first.stderr
    tip1 = _git(h.remote, "rev-parse", BRANCH)
    assert _payload(first.stdout)["verification"] == {
        "status": "passed", "errors": [], "head_sha": tip1, "recorded": True, "merge_blocked": False,
    }
    assert h.marker() == {"head": tip1, "run_id": "3001", "status": "passed"}
    assert automerge(monkeypatch, tmp_path, h.pr_body(), tip1)["result"] == "merged"

    # Run 2: base moves, a new advisory appears, and the audit times out.
    h.push_base_commit("README.md")
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    h.fail_flag.write_text("1")
    second = h.run()
    assert second.returncode == 0, second.stderr
    payload = _payload(second.stdout)
    assert payload["verification"]["status"] == "failed"
    assert payload["pr"]["status"] == "verification-failed"
    assert payload["summary"]["resolved"] == []
    assert _git(h.remote, "rev-parse", BRANCH) == tip1, "nothing unverified is pushed, not even a rebase"
    assert h.marker() == {"head": tip1, "run_id": "3002", "status": "failed"}
    assert any("automerge of durable PR #1 stays blocked" in w for w in payload["warnings"])
    blocked = automerge(monkeypatch, tmp_path, h.pr_body(), tip1)
    assert blocked["result"] == "blocked"
    assert "did not pass" in blocked["reason"]
    assert blocked["merge_calls"] == []

    # Run 3: the audit works again; the new head is verified and mergeable.
    h.fail_flag.unlink()
    third = h.run()
    assert third.returncode == 0, third.stderr
    tip3 = _git(h.remote, "rev-parse", BRANCH)
    assert tip3 != tip1
    assert [e["package"] for e in _payload(third.stdout)["summary"]["resolved"]] == ["vendor/beta"]
    assert h.marker() == {"head": tip3, "run_id": "3003", "status": "passed"}
    assert automerge(monkeypatch, tmp_path, h.pr_body(), tip1)["result"] == "blocked", "stale head"
    assert automerge(monkeypatch, tmp_path, h.pr_body(), tip3)["result"] == "merged"


def test_failed_verification_without_findings_keeps_legacy_branches(tmp_path):
    h = GateHarness(tmp_path)
    h.push_side_branch("deps/vendor_alpha_1.0.1", "chore: apply composer security updates", sentinel_identity=True)
    h.fail_flag.write_text("1")

    result = h.run()

    assert result.returncode == 0, result.stderr
    assert _payload(result.stdout)["verification"]["status"] == "failed"
    assert "deps/vendor_alpha_1.0.1" in h.remote_heads(), "no clean-audit cleanup after a failed audit"
    assert BRANCH not in h.remote_heads()


def _verified_first_run(h: GateHarness) -> str:
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")
    first = h.run()
    assert first.returncode == 0, first.stderr
    tip = _git(h.remote, "rev-parse", BRANCH)
    assert h.marker() == {"head": tip, "run_id": "3001", "status": "passed"}
    return tip


@pytest.mark.parametrize("fault", ["reject", "ignore"])
def test_failed_final_audit_with_unrecorded_failure_keeps_pr_blocked(tmp_path, monkeypatch, fault):
    h = GateHarness(tmp_path)
    tip1 = _verified_first_run(h)

    # Run 2: the pending record is confirmed, the final audit times out and
    # the failure record is rejected (or accepted without being applied).
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    h.fail_flag.write_text("final")
    h.fault_body_writes(fault, allowed=1)
    second = h.run()
    assert second.returncode == 0, second.stderr
    assert h.composer_calls().count("audit") == 2
    verification = _payload(second.stdout)["verification"]
    assert (verification["status"], verification["recorded"], verification["merge_blocked"]) == ("failed", False, True)
    assert verification["head_sha"] == tip1
    assert _git(h.remote, "rev-parse", BRANCH) == tip1
    assert h.marker() == {"head": tip1, "run_id": "3002", "status": "pending"}
    assert any("pending record keeps automerge blocked" in w for w in _payload(second.stdout)["warnings"])
    blocked = automerge(monkeypatch, tmp_path, h.pr_body(), tip1)
    assert blocked["result"] == "blocked"
    assert "status 'pending'" in blocked["reason"]
    assert blocked["merge_calls"] == []

    # Run 3: audits and writes work again; the new head is verified and merged.
    h.fail_flag.unlink()
    h.fault_body_writes(None)
    third = h.run()
    assert third.returncode == 0, third.stderr
    tip3 = _git(h.remote, "rev-parse", BRANCH)
    assert tip3 != tip1
    assert h.marker() == {"head": tip3, "run_id": "3003", "status": "passed"}
    assert automerge(monkeypatch, tmp_path, h.pr_body(), tip3)["result"] == "merged"


@pytest.mark.parametrize("fault", ["reject", "ignore"])
def test_unpublished_passed_verification_keeps_pr_blocked(tmp_path, monkeypatch, fault):
    h = GateHarness(tmp_path)
    tip1 = _verified_first_run(h)

    # Run 2 remediates and verifies a new head, but cannot publish "passed".
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    h.fault_body_writes(fault, allowed=1)
    second = h.run()
    assert second.returncode == 0, second.stderr
    tip2 = _git(h.remote, "rev-parse", BRANCH)
    assert tip2 != tip1
    payload = _payload(second.stdout)
    assert payload["verification"] == {
        "status": "passed", "errors": [], "head_sha": tip2, "recorded": False, "merge_blocked": True,
    }
    assert any("passed but was not recorded" in w for w in payload["warnings"])
    assert h.marker() == {"head": tip1, "run_id": "3002", "status": "pending"}
    for head in (tip1, tip2):
        blocked = automerge(monkeypatch, tmp_path, h.pr_body(), head)
        assert blocked["result"] == "blocked"
        assert blocked["merge_calls"] == []

    # Run 3 re-verifies the unchanged head and restores eligibility.
    h.fault_body_writes(None)
    third = h.run()
    assert third.returncode == 0, third.stderr
    assert _git(h.remote, "rev-parse", BRANCH) == tip2
    assert h.marker() == {"head": tip2, "run_id": "3003", "status": "passed"}
    assert automerge(monkeypatch, tmp_path, h.pr_body(), tip2)["result"] == "merged"


@pytest.mark.parametrize("fault", ["reject", "ignore"])
def test_unconfirmed_invalidation_stops_before_audit(tmp_path, fault):
    h = GateHarness(tmp_path)
    tip1 = _verified_first_run(h)
    # Work a normal run would do: rebase onto a moved base, remediate a new
    # advisory and retire a renamed legacy branch.
    h.push_side_branch("deps/vendor_alpha_1.0.1", SENTINEL_SUBJECT, sentinel_identity=True)
    h.push_base_commit("README.md")
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    h.fault_body_writes(fault)
    refs_before = _git(h.remote, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")
    requests_before = len(h.state()["requests"])

    result = h.run()

    assert result.returncode == 0, result.stderr
    payload = _payload(result.stdout)
    assert payload["pr"]["status"] == "verification-blocked"
    assert payload["verification"]["status"] == "failed"
    assert payload["verification"]["recorded"] is False
    assert any("Could not withdraw the previous audit verification" in w for w in payload["warnings"])
    assert [c for c in h.composer_calls() if c in {"audit", "update", "require", "show"}] == []
    assert _git(h.remote, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads") == refs_before
    body_writes = [
        r for r in h.state()["requests"][requests_before:]
        if r["method"] == "PATCH" and "body" in r["body"]
    ]
    assert len(body_writes) == 1, "only the unconfirmed invalidation attempt"
    # Nothing new was learned, so the earlier record of the unchanged head stays.
    assert h.marker() == {"head": tip1, "run_id": "3001", "status": "passed"}


@pytest.mark.parametrize("final_fault", ["reject", "ignore"])
def test_later_renderer_write_does_not_revive_an_earlier_record(tmp_path, monkeypatch, final_fault):
    h = GateHarness(tmp_path)
    tip1 = _verified_first_run(h)

    # Run 2: the pending record applies, the final "failed" record does not,
    # and the run section the renderer appends afterwards does.
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    h.fail_flag.write_text("final")
    h.plan_body_writes([None, final_fault, None])
    second = h.run()
    assert second.returncode == 0, second.stderr
    verification = _payload(second.stdout)["verification"]
    assert (verification["status"], verification["recorded"], verification["merge_blocked"]) == ("failed", False, True)
    assert "## Sentinel Run 3002" in h.pr_body(), "the renderer wrote its run section"
    assert h.marker() == {"head": tip1, "run_id": "3002", "status": "pending"}
    blocked = automerge(monkeypatch, tmp_path, h.pr_body(), tip1)
    assert blocked["result"] == "blocked"
    assert blocked["merge_calls"] == []
