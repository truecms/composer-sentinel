"""End-to-end automerge safety gates against a local fake GitHub API (issue #34)."""

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"
REPO = "truecms/example"
HEAD_SHA = "a" * 40
ACTOR = "sentinel-bot"


def verified_body(status="passed", head=HEAD_SHA):
    marker = json.dumps({"head": head, "run_id": "7", "status": status}, sort_keys=True)
    return f"Automated Composer Sentinel security updates.\n\n<!-- composer-sentinel-verification: {marker} -->\n"


def make_pull(ref="deps/composer-sentinel", head_repo=REPO, author=ACTOR, number=42, body=None):
    return {
        "number": number,
        "title": "Composer Sentinel",
        "body": verified_body() if body is None else body,
        "html_url": f"https://github.com/{REPO}/pull/{number}",
        "state": "open",
        "user": {"login": author},
        "head": {"ref": ref, "sha": HEAD_SHA, "repo": {"full_name": head_repo}},
        "base": {"ref": "main", "sha": "b" * 40, "repo": {"full_name": REPO}},
        "mergeable": True,
        "mergeable_state": "clean",
    }


class FakeGitHub:
    def __init__(self, pulls, files=None, runs=None, status=None, user=None):
        self.pulls = pulls
        self.files = files if files is not None else [
            {"filename": "composer.json", "status": "modified"},
            {"filename": "composer.lock", "status": "modified"},
        ]
        self.runs = runs if runs is not None else [
            {"id": 1, "name": "tests", "status": "completed", "conclusion": "success"}
        ]
        self.status = status or {"state": "pending", "statuses": []}
        self.user = user if user is not None else {"login": ACTOR}
        self.merge_calls = []
        self.requests = []
        self.files_after_retarget = None
        # Retarget behaviour: HTTP status of PATCH, and whether it takes effect.
        self.retarget_status = 200
        self.retarget_applies = True
        # Head SHA reported after the Nth GET of a single pull (None: never moves).
        self.head_moves_after_gets = None
        # (N, body): body reported after the Nth GET of a single pull.
        self.body_after_gets = None
        self.pull_gets = 0


def make_handler(state: FakeGitHub):
    prefix = f"/repos/{REPO}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silence
            pass

        def _send(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            path = url.path
            state.requests.append(("GET", self.path))
            page = int(query.get("page", ["1"])[0])
            if path == "/user":
                return self._send(200, state.user) if state.user else self._send(403, {"message": "nope"})
            if path == f"{prefix}/pulls":
                head = query.get("head", [""])[0]
                owner, _, ref = head.partition(":")
                # Mimic GitHub: filter by head owner + branch.
                matches = [
                    p for p in state.pulls
                    if p["head"]["ref"] == ref and p["head"]["repo"]["full_name"].split("/")[0] == owner
                ] if head else state.pulls
                return self._send(200, matches if page == 1 else [])
            if path.startswith(f"{prefix}/pulls/") and path.endswith("/files"):
                return self._send(200, state.files if page == 1 else [])
            if path.startswith(f"{prefix}/pulls/"):
                number = int(path.rsplit("/", 1)[1])
                state.pull_gets += 1
                for pull in state.pulls:
                    if pull["number"] == number:
                        if state.head_moves_after_gets is not None and state.pull_gets > state.head_moves_after_gets:
                            pull["head"]["sha"] = "d" * 40
                        if state.body_after_gets and state.pull_gets > state.body_after_gets[0]:
                            pull["body"] = state.body_after_gets[1]
                        return self._send(200, pull)
                return self._send(404, {"message": "Not Found"})
            if path == f"{prefix}/commits/{HEAD_SHA}/status":
                return self._send(200, state.status)
            if path == f"{prefix}/commits/{HEAD_SHA}/check-runs":
                runs = state.runs if page == 1 else []
                return self._send(200, {"total_count": len(state.runs), "check_runs": runs})
            if path == f"{prefix}/issues":
                return self._send(200, [])
            return self._send(404, {"message": f"unhandled {path}"})

        def do_PUT(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            state.requests.append(("PUT", self.path))
            if self.path.endswith("/merge"):
                state.merge_calls.append(body)
                return self._send(200, {"merged": True, "sha": "c" * 40})
            return self._send(404, {"message": "unhandled"})

        def do_PATCH(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            state.requests.append(("PATCH", self.path))
            if "base" in body:
                if state.retarget_status >= 400:
                    return self._send(state.retarget_status, {"message": "Validation Failed"})
                number = int(self.path.rsplit("/", 1)[1])
                for pull in state.pulls:
                    if pull["number"] == number and state.retarget_applies:
                        pull["base"]["ref"] = body["base"]
                # The diff is computed against the new base.
                if state.files_after_retarget is not None:
                    state.files = state.files_after_retarget
            return self._send(200, {})

        def do_POST(self):
            state.requests.append(("POST", self.path))
            return self._send(201, {"number": 1})

    return Handler


@pytest.fixture
def run_automerge(tmp_path):
    servers = []

    def _run(state: FakeGitHub, **request_overrides):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        request = {
            "repo": REPO,
            "run_id": "1",
            "pr_number": 0,
            "branch_prefix": "deps/",
            "branch_name": "deps/composer-sentinel",
            "branch_candidates": ["deps/composer-sentinel", "deps/example"],
            "production_branch": "main",
            "pr_base": "main",
            "merge_method": "merge",
            "required_checks": [],
            "checks_ok": True,
            "allow_merge": True,
            "force_merge": False,
            "git_actor": {"username": None, "token_secret": None},
        }
        request.update(request_overrides)
        request_path = tmp_path / "request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in {"AUTOMERGE_TEST_MODE", "GITHUB_STEP_SUMMARY"}}
        env.update({
            "COMPOSER_SENTINEL_TOKEN": "test-token",
            "GITHUB_API_URL": f"http://127.0.0.1:{server.server_address[1]}",
        })
        env.pop("GITHUB_TOKEN", None)
        result = subprocess.run(
            [str(ENTRYPOINT), "automerge", "--request", str(request_path), "--output", "json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout.strip().splitlines()[-1]), result.stderr

    yield _run
    for server in servers:
        server.shutdown()


@pytest.fixture
def run_generated(tmp_path):
    """Run `entrypoint.sh automerge` without --request, so the request is generated."""
    servers = []

    def _run(state: FakeGitHub, required_checks: str = "", policy: str = ""):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        workspace = tmp_path / "workspace"
        (workspace / ".github").mkdir(parents=True, exist_ok=True)
        (workspace / ".github" / "composer-sentinel-settings.yml").write_text(
            "production:\n  branch: main\nruntime:\n  php:\n    version: '8.3'\n"
            "pr:\n  base: main\nmerge_policy:\n  allow_auto_merge: true\n" + policy,
            encoding="utf-8",
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("INPUT_")
            and k not in {"AUTOMERGE_TEST_MODE", "GITHUB_STEP_SUMMARY", "GITHUB_TOKEN"}
        }
        env.update({
            "COMPOSER_SENTINEL_TOKEN": "test-token",
            "GITHUB_API_URL": f"http://127.0.0.1:{server.server_address[1]}",
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_WORKSPACE": str(workspace),
            "INPUT_REQUIRED_CHECKS": required_checks,
        })
        result = subprocess.run(
            [str(ENTRYPOINT), "automerge", "--output", "json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout.strip().splitlines()[-1]), result.stderr

    yield _run
    for server in servers:
        server.shutdown()


def test_merges_sentinel_pr_when_all_checks_green(run_automerge):
    state = FakeGitHub([make_pull()])
    payload, _ = run_automerge(state)
    assert payload["result"] == "merged", payload
    assert state.merge_calls == [{"merge_method": "merge", "sha": HEAD_SHA}]


def test_merges_when_no_statuses_or_check_runs_exist(run_automerge):
    state = FakeGitHub([make_pull()], runs=[], status={"state": "pending", "statuses": []})
    payload, _ = run_automerge(state)
    assert payload["result"] == "merged", payload


def test_fork_pr_is_never_selected(run_automerge):
    state = FakeGitHub([make_pull(head_repo="attacker/example")])
    payload, _ = run_automerge(state)
    assert payload["result"] == "skipped"
    assert state.merge_calls == []


def test_explicit_fork_pr_number_is_refused(run_automerge):
    state = FakeGitHub([make_pull(head_repo="attacker/example")])
    payload, _ = run_automerge(state, pr_number=42)
    assert payload["result"] == "blocked"
    assert "Head repository" in payload["reason"]
    assert state.merge_calls == []


def test_other_deps_branch_is_not_selected(run_automerge):
    state = FakeGitHub([make_pull(ref="deps/anything")])
    payload, _ = run_automerge(state)
    assert payload["result"] == "skipped"
    assert state.merge_calls == []


def test_human_authored_durable_pr_is_refused(run_automerge):
    state = FakeGitHub([make_pull(author="some-human")])
    payload, _ = run_automerge(state)
    assert payload["result"] == "blocked"
    assert "author" in payload["reason"]
    assert state.merge_calls == []
    assert not any(method == "PATCH" for method, _ in state.requests), "must not retarget"


def test_configured_actor_overrides_token_user(run_automerge):
    state = FakeGitHub([make_pull(author="renovate-like-bot")], user={"login": "pat-owner"})
    payload, _ = run_automerge(state, sentinel_actor="renovate-like-bot")
    assert payload["result"] == "merged", payload


def test_non_composer_file_change_is_refused(run_automerge):
    state = FakeGitHub(
        [make_pull()],
        files=[{"filename": "composer.lock"}, {"filename": ".github/workflows/deploy.yml"}],
    )
    payload, _ = run_automerge(state)
    assert payload["result"] == "blocked"
    assert ".github/workflows/deploy.yml" in payload["reason"]
    assert state.merge_calls == []


def test_failing_check_run_blocks_merge_by_default(run_automerge):
    state = FakeGitHub(
        [make_pull()],
        runs=[
            {"id": 1, "name": "tests", "status": "completed", "conclusion": "success"},
            {"id": 2, "name": "lint", "status": "completed", "conclusion": "failure"},
        ],
    )
    payload, _ = run_automerge(state)
    assert payload["result"] == "skipped"
    assert "lint" in payload["reason"]
    assert state.merge_calls == []


def test_pending_check_run_blocks_merge_by_default(run_automerge):
    state = FakeGitHub(
        [make_pull()],
        runs=[{"id": 1, "name": "tests", "status": "in_progress", "conclusion": None}],
    )
    payload, _ = run_automerge(state)
    assert payload["result"] == "skipped"
    assert state.merge_calls == []


def test_pending_commit_status_blocks_merge_by_default(run_automerge):
    state = FakeGitHub(
        [make_pull()],
        status={"state": "pending", "statuses": [{"context": "ci/legacy", "state": "pending"}]},
    )
    payload, _ = run_automerge(state)
    assert payload["result"] == "skipped"
    assert state.merge_calls == []


def test_files_rechecked_after_retarget(run_automerge):
    pull = make_pull()
    pull["base"]["ref"] = "develop"
    state = FakeGitHub([pull])
    state.files_after_retarget = [
        {"filename": "composer.lock"},
        {"filename": "web/index.php"},
    ]
    payload, _ = run_automerge(state)
    assert any(method == "PATCH" for method, _ in state.requests)
    assert payload["result"] == "blocked"
    assert "web/index.php" in payload["reason"]
    assert state.merge_calls == []


def test_retarget_with_composer_only_diff_still_merges(run_automerge):
    pull = make_pull()
    pull["base"]["ref"] = "develop"
    state = FakeGitHub([pull])
    payload, _ = run_automerge(state)
    assert payload["result"] == "merged", payload


# --- generated request: required checks are read live (issue #67) ------------------
def test_generated_request_merges_when_required_check_passes(run_generated):
    state = FakeGitHub(
        [make_pull()],
        runs=[
            {"id": 1, "name": "tests", "status": "completed", "conclusion": "success"},
            {"id": 2, "name": "optional-lint", "status": "completed", "conclusion": "failure"},
        ],
    )
    payload, stderr = run_generated(state, required_checks="tests")
    assert payload["result"] == "merged", (payload, stderr)
    assert state.merge_calls == [{"merge_method": "merge", "sha": HEAD_SHA}]
    assert any(path.endswith(f"/commits/{HEAD_SHA}/check-runs?per_page=100&page=1&filter=latest")
               for _, path in state.requests)


def test_generated_request_accepts_successful_commit_status(run_generated):
    state = FakeGitHub(
        [make_pull()],
        runs=[],
        status={"state": "success", "statuses": [{"context": "ci/legacy", "state": "success"}]},
    )
    payload, _ = run_generated(state, required_checks="ci/legacy")
    assert payload["result"] == "merged", payload


@pytest.mark.parametrize(
    "runs",
    [
        [{"id": 1, "name": "tests", "status": "completed", "conclusion": "failure"}],
        [{"id": 1, "name": "tests", "status": "in_progress", "conclusion": None}],
        [{"id": 1, "name": "other", "status": "completed", "conclusion": "success"}],
    ],
    ids=["failed", "pending", "missing"],
)
def test_generated_request_required_check_not_green_blocks_merge(run_generated, runs):
    state = FakeGitHub([make_pull()], runs=runs)
    payload, _ = run_generated(state, required_checks="tests")
    assert payload["result"] == "skipped"
    assert payload["reason"] == "Required checks not successful."
    assert state.merge_calls == []


def test_explicit_failing_checks_flag_still_short_circuits(run_automerge):
    state = FakeGitHub([make_pull()])
    payload, _ = run_automerge(state, required_checks=["tests"], checks_ok=False)
    assert payload["result"] == "skipped"
    assert state.merge_calls == []
    assert state.requests == [], "no API calls for a request marked as failing"


def _develop_pull():
    pull = make_pull()
    pull["base"]["ref"] = "develop"
    return pull


def test_failed_retarget_blocks_merge(run_generated):
    state = FakeGitHub([_develop_pull()])
    state.retarget_status = 422
    payload, _ = run_generated(state)
    assert payload["result"] == "blocked"
    assert "retarget" in payload["reason"]
    assert state.merge_calls == []


def test_ineffective_retarget_blocks_merge(run_generated):
    state = FakeGitHub([_develop_pull()])
    state.retarget_applies = False
    payload, _ = run_generated(state)
    assert payload["result"] == "blocked"
    assert payload["reason"] == "Pull request base is 'develop', expected 'main'"
    assert state.merge_calls == []


def test_head_moving_during_evaluation_is_not_merged(run_generated):
    # Discovery (list) and retarget refresh see HEAD_SHA; later reads see a new head.
    state = FakeGitHub([_develop_pull()])
    state.head_moves_after_gets = 1
    payload, _ = run_generated(state)
    assert payload["result"] == "skipped"
    assert "head changed" in payload["reason"]
    assert state.merge_calls == []


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("Automated Composer Sentinel security updates.", "has not recorded an audit verification"),
        (verified_body(status="failed"), "did not pass (status 'failed')"),
        (verified_body(head="e" * 40), "has not been verified by Composer Sentinel"),
        (verified_body() + verified_body(), "more than one"),
    ],
    ids=["missing", "failed", "stale-head", "duplicated"],
)
def test_unverified_head_is_never_merged(run_generated, body, reason):
    state = FakeGitHub([make_pull(body=body)])
    payload, _ = run_generated(state)
    assert payload["result"] == "blocked"
    assert reason in payload["reason"]
    assert state.merge_calls == []


def test_force_merge_still_requires_verification(run_generated):
    state = FakeGitHub([make_pull(body=verified_body(status="failed"))])
    payload, _ = run_generated(state, policy="  force: true\n")
    assert payload["result"] == "blocked"
    assert state.merge_calls == []


def test_verification_withdrawn_during_checks_is_not_merged(run_generated):
    # The same head stays open, but a new Sentinel run replaces the passed
    # record with a pending one after every earlier read of the pull.
    baseline = FakeGitHub([make_pull()])
    assert run_generated(baseline)[0]["result"] == "merged"
    state = FakeGitHub([make_pull()])
    state.body_after_gets = (baseline.pull_gets - 1, verified_body(status="pending"))
    payload, _ = run_generated(state)
    assert payload["result"] == "blocked"
    assert "did not pass (status 'pending')" in payload["reason"]
    assert state.merge_calls == []
