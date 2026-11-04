"""Durable PR lifecycle: one stable branch, reused and updated in place (#37)."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"
BRANCH = "deps/composer-sentinel"
SENTINEL_SUBJECT = "chore: apply composer security updates"
SENTINEL_NAME = "Composer Sentinel"
SENTINEL_EMAIL = "bot@example.invalid"

# Fake GitHub REST API, injected into every Python process via sitecustomize.
FAKE_GITHUB = r'''
import io
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request

_state_path = os.environ.get("FAKE_GH_STATE")
_real_urlopen = urllib.request.urlopen


class _Response(io.BytesIO):
    def __init__(self, status, payload):
        super().__init__(json.dumps(payload).encode("utf-8"))
        self._status = status

    def getcode(self):
        return self._status

    def getheaders(self):
        return [("Content-Type", "application/json")]


def _body_write_fault(state):
    """``body_write_fault`` ("reject" or "ignore") once ``body_writes_allowed`` are used."""
    fault = state.get("body_write_fault")
    allowed = state.get("body_writes_allowed", 0)
    if fault and allowed > 0:
        state["body_writes_allowed"] = allowed - 1
        return None
    return fault


def _handle(method, path, query, body):
    with open(_state_path, encoding="utf-8") as fh:
        state = json.load(fh)
    state["requests"].append({"method": method, "path": path, "query": query, "body": body})
    status, payload = 200, {}
    match = re.match(r"^/repos/[^/]+/[^/]+/pulls(?:/(\d+))?$", path)
    commit = re.match(r"^/repos/[^/]+/[^/]+/commits/([0-9a-f]+)$", path)
    if match and not match.group(1) and method == "GET" and state.get("fail_pulls_list"):
        status, payload = 422, {"message": "Validation Failed"}
    elif match and not match.group(1) and method == "GET":
        head = (query.get("head") or [""])[0].split(":", 1)[-1]
        payload = [p for p in state["pulls"] if p["state"] == "open" and (not head or p["head"]["ref"] == head)]
    elif match and not match.group(1) and method == "POST":
        number = len(state["pulls"]) + 1
        pr = {
            "number": number,
            "html_url": f"https://github.com/truecms/example/pull/{number}",
            "title": body.get("title"),
            "body": body.get("body"),
            "state": "open",
            "head": {"ref": body.get("head")},
            "base": {"ref": body.get("base")},
        }
        state["pulls"].append(pr)
        status, payload = 201, pr
    elif match and match.group(1):
        pr = next((p for p in state["pulls"] if p["number"] == int(match.group(1))), None)
        if pr is None:
            status, payload = 404, {"message": "Not Found"}
        else:
            fault = _body_write_fault(state) if method == "PATCH" and "body" in body else None
            if fault == "reject":
                status, payload = 422, {"message": "Validation Failed"}
            else:
                if method == "PATCH":
                    # "ignore": GitHub answers 200 but leaves the body unchanged.
                    fields = {"title", "state"} if fault == "ignore" else {"title", "body", "state"}
                    pr.update({k: v for k, v in body.items() if k in fields})
                payload = pr
    elif commit:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", commit.group(1)],
            cwd=os.environ["FAKE_GH_REMOTE"], capture_output=True, text=True,
        ).stdout
        an, ae, cn, ce, message = out.split("\0", 4)
        payload = {"sha": commit.group(1), "commit": {
            "message": message,
            "author": {"name": an, "email": ae},
            "committer": {"name": cn, "email": ce},
        }}
        # Simulate another actor updating a branch right after inspection.
        remote = os.environ["FAKE_GH_REMOTE"]
        for branch in state.get("move_on_inspect", []):
            tip = subprocess.run(["git", "rev-parse", f"refs/heads/{branch}"], cwd=remote,
                                 capture_output=True, text=True).stdout.strip()
            if tip == commit.group(1):
                tree = subprocess.run(["git", "rev-parse", f"{tip}^{{tree}}"], cwd=remote,
                                      capture_output=True, text=True).stdout.strip()
                new = subprocess.run(["git", "commit-tree", tree, "-p", tip, "-m", "concurrent update"],
                                     cwd=remote, capture_output=True, text=True,
                                     env={**os.environ, "GIT_AUTHOR_NAME": "Other", "GIT_AUTHOR_EMAIL": "o@example.invalid",
                                          "GIT_COMMITTER_NAME": "Other", "GIT_COMMITTER_EMAIL": "o@example.invalid"}).stdout.strip()
                subprocess.run(["git", "update-ref", f"refs/heads/{branch}", new], cwd=remote, check=True)
    elif method == "GET":
        payload = []
    with open(_state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    return status, payload


def _fake_urlopen(request, *args, **kwargs):
    url = request.full_url if isinstance(request, urllib.request.Request) else str(request)
    if not url.startswith("https://api.github.com"):
        return _real_urlopen(request, *args, **kwargs)
    parsed = urllib.parse.urlparse(url)
    method = request.get_method() if isinstance(request, urllib.request.Request) else "GET"
    raw = request.data if isinstance(request, urllib.request.Request) else None
    body = json.loads(raw) if raw else {}
    status, payload = _handle(method, parsed.path, urllib.parse.parse_qs(parsed.query), body)
    if status >= 400:
        raise urllib.error.HTTPError(url, status, "error", {}, io.BytesIO(json.dumps(payload).encode()))
    return _Response(status, payload)


if _state_path:
    import urllib.error  # noqa: F401
    urllib.request.urlopen = _fake_urlopen

# This module shadows the repository's own sitecustomize; run it too.
_repo_site = os.path.join(os.environ.get("FAKE_REPO_ROOT", ""), "sitecustomize.py")
if os.path.isfile(_repo_site):
    import runpy
    runpy.run_path(_repo_site)
'''

FAKE_COMPOSER = r'''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
advisories = json.loads(Path(os.environ["FAKE_ADVISORIES"]).read_text(encoding="utf-8"))
lock_path = Path.cwd() / "composer.lock"

if args == ["--version"]:
    print("Composer version 2.8.0")
    sys.exit(0)

if args and args[0] == "audit":
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    versions = {p["name"]: p["version"] for p in lock.get("packages", [])}
    found = {}
    for package, info in advisories.items():
        if not versions.get(package, "").startswith(info["fixed"]):
            found[package] = [{
                "advisoryId": info["id"],
                "severity": "high",
                "title": f"{package} advisory",
                "patchedVersions": ">=" + info["fixed"],
                "cve": "",
                "link": "https://example.com/" + info["id"],
                "reportedAt": "2026-01-01T00:00:00Z",
            }]
    print(json.dumps({"advisories": found}))
    sys.exit(1 if found else 0)

if args and args[0] == "update":
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    requested = {a for a in args[1:] if "/" in a}
    for pkg in lock.get("packages", []):
        if pkg["name"] in requested and pkg["name"] in advisories:
            pkg["version"] = advisories[pkg["name"]]["fixed"]
    lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True), encoding="utf-8")
    sys.exit(0)

if args and args[0] == "show":
    print(json.dumps({"versions": []}))
    sys.exit(0)

sys.exit(0)
'''


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _payload(stdout: str) -> dict:
    start = stdout.find("{")
    assert start >= 0, stdout
    return json.loads(stdout[start:])


class Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.remote = tmp_path / "origin.git"
        self.runs = 0
        self.gh_state = tmp_path / "gh-state.json"
        self.gh_state.write_text(json.dumps({"pulls": [], "requests": []}), encoding="utf-8")
        self.advisories = tmp_path / "advisories.json"
        self.advisories.write_text("{}", encoding="utf-8")

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        composer = bin_dir / "composer"
        composer.write_text(FAKE_COMPOSER, encoding="utf-8")
        composer.chmod(0o755)
        php = bin_dir / "php"
        php.write_text("#!/usr/bin/env bash\necho 'PHP 8.3.30 (cli)'\n", encoding="utf-8")
        php.chmod(0o755)
        self.bin_dir = bin_dir
        site_dir = tmp_path / "site"
        site_dir.mkdir()
        (site_dir / "sitecustomize.py").write_text(FAKE_GITHUB, encoding="utf-8")
        self.site_dir = site_dir

        seed = tmp_path / "seed"
        seed.mkdir()
        _git(seed, "init", "-b", "main")
        _git(seed, "config", "user.name", "Test User")
        _git(seed, "config", "user.email", "test@example.com")
        policy = seed / ".github" / "composer-sentinel-settings.yml"
        policy.parent.mkdir(parents=True)
        policy.write_text("mode:\n  strategy: require\n  min_severity: high\npr:\n  base: main\n", encoding="utf-8")
        (seed / "composer.json").write_text(
            json.dumps({"name": "example/project", "require": {"vendor/alpha": "^1.0", "vendor/beta": "^2.0"}}, indent=2),
            encoding="utf-8",
        )
        (seed / "composer.lock").write_text(
            json.dumps(
                {"packages": [
                    {"name": "vendor/alpha", "version": "1.0.0", "require": {}},
                    {"name": "vendor/beta", "version": "2.0.0", "require": {}},
                ]},
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        _git(seed, "add", ".")
        _git(seed, "commit", "-m", "Initial fixture")
        subprocess.run(["git", "init", "--bare", str(self.remote)], check=True, capture_output=True)
        _git(seed, "remote", "add", "origin", str(self.remote))
        _git(seed, "push", "origin", "main")
        self.seed = seed

    def add_advisory(self, package: str, fixed: str, advisory_id: str) -> None:
        data = json.loads(self.advisories.read_text(encoding="utf-8"))
        data[package] = {"fixed": fixed, "id": advisory_id}
        self.advisories.write_text(json.dumps(data), encoding="utf-8")

    def set_base_version(self, package: str, version: str) -> None:
        lock_path = self.seed / "composer.lock"
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        for pkg in lock["packages"]:
            if pkg["name"] == package:
                pkg["version"] = version
        lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True), encoding="utf-8")
        _git(self.seed, "add", "composer.lock")
        _git(self.seed, "commit", "-m", f"Bump {package} to {version}")
        _git(self.seed, "push", "origin", "main")

    def push_base_commit(self, name: str) -> None:
        (self.seed / name).write_text("content\n", encoding="utf-8")
        _git(self.seed, "add", name)
        _git(self.seed, "commit", "-m", f"Add {name}")
        _git(self.seed, "push", "origin", "main")

    def push_side_branch(self, branch: str, subject: str, sentinel_identity: bool = False) -> None:
        _git(self.seed, "checkout", "-b", branch)
        (self.seed / "side.txt").write_text(branch, encoding="utf-8")
        _git(self.seed, "add", "side.txt")
        identity = []
        if sentinel_identity:
            identity = ["-c", f"user.name={SENTINEL_NAME}", "-c", f"user.email={SENTINEL_EMAIL}"]
        _git(self.seed, *identity, "commit", "-m", subject)
        _git(self.seed, "push", "origin", branch)
        _git(self.seed, "checkout", "main")

    def run(self) -> subprocess.CompletedProcess:
        """Emulate a fresh actions/checkout (depth 1, main only) and run Sentinel."""
        self.runs += 1
        workspace = self.tmp / f"ws{self.runs}"
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", "main", f"file://{self.remote}", str(workspace)],
            check=True,
            capture_output=True,
        )
        env = {
            **os.environ,
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_REPOSITORY": "truecms/example",
            "GITHUB_RUN_ID": str(3000 + self.runs),
            "GITHUB_TOKEN": "fake-test-token",
            "PATH": f"{self.bin_dir}:{os.environ.get('PATH', '')}",
            # Listing ROOT after the fake keeps the entrypoint from prepending it
            # (and its sitecustomize) ahead of the fake GitHub API.
            "PYTHONPATH": f"{self.site_dir}:{ROOT}:{os.environ.get('PYTHONPATH', '')}",
            "FAKE_REPO_ROOT": str(ROOT),
            "FAKE_GH_STATE": str(self.gh_state),
            "FAKE_GH_REMOTE": str(self.remote),
            "FAKE_ADVISORIES": str(self.advisories),
            "SENTINEL_SKIP_RUNTIME_INSTALL": "1",
            "SENTINEL_GIT_NAME": SENTINEL_NAME,
            "SENTINEL_GIT_EMAIL": SENTINEL_EMAIL,
            # Like a fresh runner: no global git identity to fall back on.
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.useConfigOnly",
            "GIT_CONFIG_VALUE_0": "true",
        }
        for key in ("COMPOSER_SENTINEL_TOKEN", "INPUT_POLICY_PATH", "INPUT_POLICY-PATH", "GITHUB_STEP_SUMMARY"):
            env.pop(key, None)
        return subprocess.run(
            [str(ENTRYPOINT), "sentinel"], cwd=ROOT, env=env, capture_output=True, text=True, check=False
        )

    def state(self) -> dict:
        return json.loads(self.gh_state.read_text(encoding="utf-8"))

    def remote_heads(self) -> set:
        out = _git(self.remote, "for-each-ref", "--format=%(refname:short)", "refs/heads")
        return set(out.split())

    def posts(self) -> list:
        return [r for r in self.state()["requests"] if r["method"] == "POST" and r["path"].endswith("/pulls")]


def test_consecutive_runs_reuse_single_durable_pr(tmp_path):
    h = Harness(tmp_path)
    # Legacy branches written by Sentinel: retired.
    h.push_side_branch("deps/vendor_alpha_1.0.1", SENTINEL_SUBJECT, sentinel_identity=True)
    h.push_side_branch("deps/example", SENTINEL_SUBJECT, sentinel_identity=True)
    # Kept: other author, unrelated subject, or a name outside the legacy patterns.
    h.push_side_branch("deps/vendor_beta_2.0.1", SENTINEL_SUBJECT)
    h.push_side_branch("deps/feature_keep", "feat: unrelated work", sentinel_identity=True)
    h.push_side_branch("deps/random_thing", SENTINEL_SUBJECT, sentinel_identity=True)
    kept = {"deps/vendor_beta_2.0.1", "deps/feature_keep", "deps/random_thing"}

    # Run 1: first advisory opens the durable PR on the stable branch.
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")
    first = h.run()
    assert first.returncode == 0, first.stderr
    payload = _payload(first.stdout)
    assert payload["pr"]["branch"] == BRANCH
    assert payload["pr"]["status"] == "updated"
    assert payload["pr"]["number"] == 1
    assert len(h.posts()) == 1
    heads = h.remote_heads()
    assert BRANCH in heads
    assert "deps/vendor_alpha_1.0.1" not in heads, "renamed legacy branch should be retired"
    assert "deps/example" not in heads, "per-repo legacy branch should be retired"
    assert kept <= heads, "branches not proven to be Sentinel's must be left alone"
    assert h.state()["pulls"][0]["title"] == "sec: vendor/alpha -> 1.0.1"

    # Base moves on and a new advisory is published while the PR stays open.
    h.push_base_commit("README.md")
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    second = h.run()
    assert second.returncode == 0, second.stderr
    payload = _payload(second.stdout)
    assert payload["pr"]["branch"] == BRANCH
    assert payload["pr"]["number"] == 1
    assert payload["pr"]["status"] == "updated"
    assert [e["package"] for e in payload["summary"]["resolved"]] == ["vendor/beta"]
    assert len(h.posts()) == 1, "no second PR may be opened"
    pulls = h.state()["pulls"]
    assert len(pulls) == 1
    assert pulls[0]["title"] == "sec: vendor/alpha -> 1.0.1, vendor/beta -> 2.0.1"

    # Branch was rebased onto the new base and the new fix is a new commit.
    subjects = _git(h.remote, "log", "--format=%s", "main.." + BRANCH).splitlines()
    assert subjects == [SENTINEL_SUBJECT, SENTINEL_SUBJECT]
    _git(h.remote, "merge-base", "--is-ancestor", "main", BRANCH)
    lock = json.loads(_git(h.remote, "show", f"{BRANCH}:composer.lock"))
    versions = {p["name"]: p["version"] for p in lock["packages"]}
    assert versions == {"vendor/alpha": "1.0.1", "vendor/beta": "2.0.1"}

    # Run 3: nothing new; PR is reported but left untouched.
    tip = _git(h.remote, "rev-parse", BRANCH)
    third = h.run()
    assert third.returncode == 0, third.stderr
    payload = _payload(third.stdout)
    assert payload["pr"]["number"] == 1
    assert payload["pr"]["status"] == "unchanged"
    assert len(h.posts()) == 1
    assert _git(h.remote, "rev-parse", BRANCH) == tip
    assert {b for b in h.remote_heads() if b.startswith("deps/")} == {BRANCH} | kept


def test_rejected_push_warns_and_exits_zero(tmp_path):
    h = Harness(tmp_path)
    hook = h.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'rejected by test hook' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")

    result = h.run()

    assert result.returncode == 0, result.stderr
    assert "::warning::git push of deps/composer-sentinel failed (exit 1" in result.stderr
    assert "Traceback" not in result.stderr
    assert "extraheader" not in result.stderr
    # ::add-mask:: lines (emitted under GitHub Actions) register the secret
    # with the runner and are never shown; every other line must be clean.
    visible = [
        line for line in (result.stderr + result.stdout).splitlines()
        if not line.startswith("::add-mask::")
    ]
    assert not any("fake-test-token" in line for line in visible)
    payload = _payload(result.stdout)
    assert payload["pr"]["status"] == "push-failed"
    assert h.posts() == []
    assert BRANCH not in h.remote_heads()


def _set_pr_title(h: Harness, title: str) -> None:
    state = h.state()
    state["pulls"][0]["title"] = title
    h.gh_state.write_text(json.dumps(state), encoding="utf-8")


def test_rebase_only_run_pushes_rebased_branch(tmp_path):
    h = Harness(tmp_path)
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")
    assert h.run().returncode == 0
    old_tip = _git(h.remote, "rev-parse", BRANCH)
    # A non-`sec:` title propagated from the PR must not crash sentinel.sh.
    _set_pr_title(h, "Security fixes")

    h.push_base_commit("README.md")
    result = h.run()

    assert result.returncode == 0, result.stderr
    payload = _payload(result.stdout)
    assert payload["pr"]["number"] == 1
    assert payload["pr"]["status"] == "rebased"
    assert payload["summary"]["resolved"] == []
    assert any("`sec:` prefix" in w for w in payload["warnings"]), payload["warnings"]
    assert len(h.posts()) == 1
    assert _git(h.remote, "rev-parse", BRANCH) != old_tip
    _git(h.remote, "merge-base", "--is-ancestor", "main", BRANCH)
    subjects = _git(h.remote, "log", "--format=%s", "main.." + BRANCH).splitlines()
    assert subjects == [SENTINEL_SUBJECT]


def test_failed_pr_lookup_keeps_existing_branch(tmp_path):
    h = Harness(tmp_path)
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")
    assert h.run().returncode == 0
    old_tip = _git(h.remote, "rev-parse", BRANCH)

    state = h.state()
    state["fail_pulls_list"] = True
    h.gh_state.write_text(json.dumps(state), encoding="utf-8")
    h.add_advisory("vendor/beta", "2.0.1", "GHSA-beta-0001")
    result = h.run()

    assert result.returncode == 0, result.stderr
    assert "Failed to query existing durable PRs" in result.stderr
    # An open PR's verification record cannot be withdrawn without its number,
    # so the run stops before auditing and leaves the branch untouched (#67).
    assert _payload(result.stdout)["pr"]["status"] == "verification-blocked"
    assert _git(h.remote, "rev-parse", BRANCH) == old_tip
    assert len(h.posts()) == 1


def test_rebuilt_branch_is_pushed_without_new_remediation(tmp_path):
    h = Harness(tmp_path)
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")
    assert h.run().returncode == 0
    # The base fixes the advisory itself, on the same lockfile line: the
    # durable branch no longer rebases cleanly and nothing is left to fix.
    h.set_base_version("vendor/alpha", "1.0.1-p1")

    result = h.run()

    assert result.returncode == 0, result.stderr
    assert "rebuilding it from the base branch" in result.stderr
    payload = _payload(result.stdout)
    assert payload["pr"]["number"] == 1
    assert payload["pr"]["status"] == "rebased"
    assert payload["summary"]["resolved"] == []
    assert _git(h.remote, "rev-parse", BRANCH) == _git(h.remote, "rev-parse", "main")
    assert len(h.posts()) == 1


def test_legacy_branch_updated_after_inspection_is_kept(tmp_path):
    h = Harness(tmp_path)
    h.push_side_branch("deps/vendor_alpha_1.0.1", SENTINEL_SUBJECT, sentinel_identity=True)
    state = h.state()
    state["move_on_inspect"] = ["deps/vendor_alpha_1.0.1"]
    h.gh_state.write_text(json.dumps(state), encoding="utf-8")
    h.add_advisory("vendor/alpha", "1.0.1", "GHSA-alpha-0001")

    result = h.run()

    assert result.returncode == 0, result.stderr
    assert "Kept obsolete branch deps/vendor_alpha_1.0.1" in result.stderr
    assert "deps/vendor_alpha_1.0.1" in h.remote_heads()
    subject = _git(h.remote, "log", "-1", "--format=%s", "deps/vendor_alpha_1.0.1")
    assert subject == "concurrent update"
