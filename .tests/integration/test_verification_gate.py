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

import test_automerge_safety as automerge_fake
from test_durable_pr_lifecycle import BRANCH, Harness, _git, _payload

MARKER = "<!-- composer-sentinel-verification: "


class GateHarness(Harness):
    """Harness whose composer audit can be made to time out."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.fail_flag = tmp_path / "audit-fails"
        real = self.bin_dir / "composer-real"
        (self.bin_dir / "composer").rename(real)
        wrapper = self.bin_dir / "composer"
        wrapper.write_text(
            "#!/usr/bin/env bash\n"
            f'if [[ "$1" == "audit" && -f "{self.fail_flag}" ]]; then\n'
            "  echo \"Command 'composer audit' timed out after 900s\" >&2; exit 124\n"
            "fi\n"
            f'exec "{real}" "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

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
        "status": "passed", "errors": [], "head_sha": tip1, "recorded": True,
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
