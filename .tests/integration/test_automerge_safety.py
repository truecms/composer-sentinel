"""End-to-end automerge safety gates against a local fake GitHub API (issue #34)."""

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"
REPO = "truecms/example"
HEAD_SHA = "a" * 40
ACTOR = "sentinel-bot"


def make_pull(ref="deps/composer-sentinel", head_repo=REPO, author=ACTOR, number=42):
    return {
        "number": number,
        "title": "Composer Sentinel",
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
                for pull in state.pulls:
                    if pull["number"] == number:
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
                number = int(self.path.rsplit("/", 1)[1])
                for pull in state.pulls:
                    if pull["number"] == number:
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
