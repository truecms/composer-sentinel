"""Remediation safety gates through the normal sentinel entrypoint (issue #67).

- mode.max_bump applies to every package composer.lock changes, including
  shared dependencies moved by --with-all-dependencies.
- mode.include_dev controls whether require-dev packages are audited/targeted.
- A failed or untrustworthy composer audit never reports a fix.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import Optional

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"

BASE_POLICY = """
production:
  branch: main
runtime:
  php:
    version: '8.3'
"""

# Driven by FAKE_CFG (JSON):
#   fixed:       {package: version}  versions that fix the advisory
#   advisories:  {package: severity} packages with an advisory until fixed
#   w_moves:     {package: version}  moved only with --with-all-dependencies
#   plain_moves: {package: version}  moved by every update/require
#   adds:        {package: version}  added to the lock by every update/require
#   require_only: [package]          only `composer require` can move these
#   audit_fail:  {"from": N, "mode": ...} audit call N (1-based) onwards misbehaves
#   audit_bits:  extra exit-code bits OR-ed into a valid audit result
FAKE_COMPOSER = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
cfg = json.loads(Path(os.environ["FAKE_CFG"]).read_text())
log_path = Path(os.environ["FAKE_COMPOSER_LOG"])
log = json.loads(log_path.read_text())
log.append(args)
log_path.write_text(json.dumps(log))
lock_path = Path.cwd() / "composer.lock"

if args == ["--version"]:
    print("Composer version 2.8.0"); sys.exit(0)
if args[:1] == ["show"]:
    print(json.dumps({"versions": cfg.get("show", [])})); sys.exit(0)
lock = json.loads(lock_path.read_text())
if args[:1] == ["audit"]:
    calls = sum(1 for entry in log if entry[:1] == ["audit"])
    fail = cfg.get("audit_fail") or {}
    if fail and calls >= fail.get("from", 1):
        mode = fail["mode"]
        if mode == "timeout":
            sys.stderr.write("Command 'composer audit' timed out after 900s\n"); sys.exit(124)
        if mode == "transport":
            sys.stderr.write("[Composer\\Downloader\\TransportException] curl error 6\n"); sys.exit(100)
        if mode == "empty":
            sys.exit(0)
        if mode == "malformed":
            print('{"advisories": {"vendor/'); sys.exit(1)
        if mode == "structure":
            print(json.dumps(["not", "an", "object"])); sys.exit(0)
        if mode == "advisories-type":
            print(json.dumps({"advisories": "none"})); sys.exit(0)
        if mode == "vulnerable-without-advisories":
            print(json.dumps({"advisories": {}})); sys.exit(1)
    sections = ["packages"] if "--no-dev" in args else ["packages", "packages-dev"]
    versions = {p["name"]: p["version"] for s in sections for p in lock.get(s, [])}
    out = {"advisories": {}, "abandoned": {}}
    for name, severity in cfg.get("advisories", {}).items():
        if name in versions and versions[name] != cfg["fixed"][name]:
            out["advisories"][name] = [
                {"advisoryId": "GHSA-" + name.split("/")[1], "severity": severity, "title": name + " advisory"}
            ]
    code = (1 if out["advisories"] else 0) | cfg.get("audit_bits", 0)
    print(json.dumps(out)); sys.exit(code)
if args[:1] in (["update"], ["require"]):
    original = json.dumps(lock, sort_keys=True)
    targets = {a.split(":")[0] for a in args[1:] if "/" in a}
    all_deps = bool({"--with-all-dependencies", "--update-with-all-dependencies"} & set(args))
    if all_deps:
        # -W also updates the dependencies of every named package.
        requires = {p["name"]: set(p.get("require", {})) for s in ("packages", "packages-dev") for p in lock.get(s, [])}
        pending = list(targets)
        while pending:
            for dep in requires.get(pending.pop(), ()):
                if dep not in targets:
                    targets.add(dep); pending.append(dep)
    if args[0] == "update":
        # An exact constraint in composer.json pins the package for composer update.
        targets -= set(cfg.get("require_only", []))
    moves = dict(cfg.get("plain_moves", {}))
    if all_deps:
        moves.update(cfg.get("w_moves", {}))
    if args[0] == "require":
        moves.update(cfg.get("require_moves", {}))
    for name, version in cfg.get("adds", {}).items():
        lock["packages"].append({"name": name, "version": version})
    for section in ("packages", "packages-dev"):
        for pkg in lock.get(section, []):
            if pkg["name"] in targets and pkg["name"] in cfg.get("fixed", {}):
                pkg["version"] = cfg["fixed"][pkg["name"]]
            if pkg["name"] in moves:
                pkg["version"] = moves[pkg["name"]]
    if args[0] == "require":
        manifest = json.loads((Path.cwd() / "composer.json").read_text())
        section = "require-dev" if "--dev" in args else "require"
        for target in args[1:]:
            if "/" in target and ":" in target:
                name, version = target.split(":", 1)
                manifest.setdefault(section, {})[name] = version
        (Path.cwd() / "composer.json").write_text(json.dumps(manifest, indent=4))
    # Like Composer, leave an unchanged lock file alone ("Nothing to modify").
    if json.dumps(lock, sort_keys=True) != original:
        lock_path.write_text(json.dumps(lock, indent=4))
    sys.exit(0)
sys.exit(0)
"""

# Unusual formatting so a re-serialised file is never byte-identical.
COMPOSER_JSON = (
    '{\n  "require" : {"vendor/app": "^1.0", "vendor/pinned": "1.0.0"},\n'
    '  "require-dev" : {"vendor/devtool": "^3.0"}\n}\n'
)


def _lock(packages, dev_packages=()) -> str:
    def entry(name, version, requires):
        return {"name": name, "version": version, "require": {r: "*" for r in requires}}

    data = {
        "packages": [entry(*p) for p in packages],
        "packages-dev": [entry(*p) for p in dev_packages],
    }
    return json.dumps(data, indent=1) + "\n\n"


DEFAULT_LOCK = _lock(
    [
        ("vendor/app", "1.0.0", ["vendor/shared"]),
        ("vendor/shared", "1.0.0", []),
        ("vendor/pinned", "1.0.0", []),
    ],
    [("vendor/devtool", "3.0.0", ["vendor/devlib"]), ("vendor/devlib", "3.0.0", [])],
)


class Run:
    def __init__(self, tmp_path: Path, policy: str, cfg: dict, lock: Optional[str] = DEFAULT_LOCK):
        self.tmp = tmp_path
        self.workspace = tmp_path / "workspace"
        self.workspace.mkdir()
        (self.workspace / ".github").mkdir()
        (self.workspace / ".github" / "composer-sentinel-settings.yml").write_text(BASE_POLICY + policy)
        (self.workspace / "composer.json").write_text(COMPOSER_JSON)
        if lock is not None:
            (self.workspace / "composer.lock").write_text(lock)
        self.original = {
            name: (self.workspace / name).read_bytes()
            for name in ("composer.json", "composer.lock")
            if (self.workspace / name).exists()
        }
        self._git("init", "-b", "main")
        self._git("config", "user.name", "Test User")
        self._git("config", "user.email", "test@example.com")
        self._git("add", ".")
        self._git("commit", "-m", "fixture")
        remote = tmp_path / "origin.git"
        subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
        self._git("remote", "add", "origin", str(remote))
        self._git("push", "-u", "origin", "main")
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "composer").write_text(FAKE_COMPOSER)
        (bin_dir / "composer").chmod(0o755)
        self.cfg_path = tmp_path / "cfg.json"
        self.cfg_path.write_text(json.dumps(cfg))
        self.log_path = tmp_path / "composer-log.json"
        self.log_path.write_text("[]")
        self.summary_path = tmp_path / "summary.md"
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("INPUT_")
            and k not in {"GITHUB_TOKEN", "COMPOSER_SENTINEL_TOKEN", "SENTINEL_POLICY_VALIDATION"}
        }
        env.update(
            {
                "GITHUB_WORKSPACE": str(self.workspace),
                "GITHUB_REPOSITORY": "truecms/example",
                "GITHUB_RUN_ID": "6701",
                "GITHUB_STEP_SUMMARY": str(self.summary_path),
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "FAKE_CFG": str(self.cfg_path),
                "FAKE_COMPOSER_LOG": str(self.log_path),
                "SENTINEL_SKIP_RUNTIME_INSTALL": "1",
            }
        )
        self.result = subprocess.run(
            [str(ENTRYPOINT), "sentinel"], cwd=ROOT, env=env, capture_output=True, text=True, check=False
        )
        self.log = json.loads(self.log_path.read_text())

    def _git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.workspace, check=True, capture_output=True, text=True
        ).stdout.strip()

    @property
    def payload(self) -> dict:
        assert self.result.returncode == 0, self.result.stderr
        return json.loads(self.result.stdout[self.result.stdout.find("{"):])

    def lock_versions(self) -> dict:
        lock = json.loads((self.workspace / "composer.lock").read_text())
        return {p["name"]: p["version"] for s in ("packages", "packages-dev") for p in lock[s]}

    def files_unchanged(self) -> bool:
        return all((self.workspace / name).read_bytes() == data for name, data in self.original.items())

    def sentinel_commits(self) -> list:
        return self._git("log", "--format=%s", "main..HEAD").splitlines()

    def calls(self, verb: str) -> list:
        return [entry for entry in self.log if entry[:1] == [verb]]

    def resolved(self) -> set:
        return {entry["package"] for entry in self.payload["summary"]["resolved"]}

    def skipped(self) -> dict:
        return {entry["package"]: entry for entry in self.payload["summary"]["skipped"]}


APP_ADVISORY = {"fixed": {"vendor/app": "1.0.1"}, "advisories": {"vendor/app": "high"}}


# --- mode.max_bump over the whole lockfile ------------------------------------------
@pytest.mark.parametrize(
    ("max_bump", "shared_version"),
    [("patch", "1.1.0"), ("patch", "2.0.0"), ("minor", "2.0.0")],
)
def test_shared_dependency_beyond_max_bump_is_rejected_and_restored(tmp_path, max_bump, shared_version):
    cfg = {**APP_ADVISORY, "plain_moves": {"vendor/shared": shared_version}}
    run = Run(tmp_path, f"mode:\n  max_bump: {max_bump}\n", cfg)
    payload = run.payload

    updates = run.calls("update")
    assert "--with-all-dependencies" in updates[0]
    assert "--with-all-dependencies" not in updates[1], "retried without -W"
    assert run.files_unchanged(), "composer.json/composer.lock must be restored byte for byte"
    assert run.resolved() == set()
    entry = run.skipped()["vendor/app"]
    assert entry["reason"] == "update-failed"
    assert f"vendor/shared 1.0.0 -> {shared_version}" in entry["justification"]
    assert f"mode.max_bump '{max_bump}'" in entry["justification"]
    assert run.sentinel_commits() == []
    assert payload["verification"]["status"] == "passed"


def test_retry_without_all_dependencies_keeps_lock_within_max_bump(tmp_path):
    cfg = {**APP_ADVISORY, "w_moves": {"vendor/shared": "1.1.0"}}
    run = Run(tmp_path, "mode:\n  max_bump: patch\n", cfg)
    payload = run.payload

    assert run.resolved() == {"vendor/app"}
    assert run.lock_versions()["vendor/shared"] == "1.0.0"
    assert run.lock_versions()["vendor/app"] == "1.0.1"
    assert any("Kept composer.lock within policy" in w for w in payload["warnings"])
    assert run.sentinel_commits() == ["chore: apply composer security updates"]


def test_minor_policy_accepts_minor_change_of_shared_dependency(tmp_path):
    cfg = {**APP_ADVISORY, "w_moves": {"vendor/shared": "1.1.0"}}
    run = Run(tmp_path, "mode:\n  max_bump: minor\n", cfg)

    assert run.resolved() == {"vendor/app"}
    assert run.lock_versions()["vendor/shared"] == "1.1.0"
    assert len(run.calls("update")) == 1


@pytest.mark.parametrize(("max_bump", "accepted"), [("patch", False), ("minor", True)])
def test_added_package_needs_minor_policy(tmp_path, max_bump, accepted):
    cfg = {**APP_ADVISORY, "adds": {"vendor/new": "1.0.0"}}
    run = Run(tmp_path, f"mode:\n  max_bump: {max_bump}\n", cfg)

    if accepted:
        assert run.resolved() == {"vendor/app"}
        assert run.lock_versions()["vendor/new"] == "1.0.0"
    else:
        assert run.files_unchanged()
        assert "vendor/new (absent) -> 1.0.0 (added)" in run.skipped()["vendor/app"]["justification"]


def test_require_fallback_is_bounded_by_max_bump(tmp_path):
    # composer update cannot move the exact-pinned package; composer require can,
    # but it also drags a shared dependency across a minor line.
    cfg = {
        "fixed": {"vendor/pinned": "1.0.1"},
        "advisories": {"vendor/pinned": "high"},
        "show": ["1.0.0", "1.0.1"],
        "require_only": ["vendor/pinned"],
        "w_moves": {"vendor/shared": "1.2.0"},
    }
    run = Run(tmp_path, "mode:\n  strategy: require\n  max_bump: patch\n", cfg)
    payload = run.payload

    requires = run.calls("require")
    assert "--update-with-all-dependencies" in requires[0]
    assert "--update-with-all-dependencies" not in requires[1], "retried without -W"
    assert run.lock_versions()["vendor/shared"] == "1.0.0"
    assert run.lock_versions()["vendor/pinned"] == "1.0.1"
    assert run.resolved() == {"vendor/pinned"}
    assert any("Kept composer.lock within policy" in w and "vendor/shared" in w for w in payload["warnings"])


def test_rejected_require_restores_composer_json_byte_for_byte(tmp_path):
    cfg = {
        "fixed": {"vendor/pinned": "1.0.1"},
        "advisories": {"vendor/pinned": "high"},
        "show": ["1.0.0", "1.0.1"],
        "require_only": ["vendor/pinned"],
        "w_moves": {"vendor/shared": "2.0.0"},
    }
    # composer update leaves vendor/pinned alone; only the require fallback
    # (with -W, then without) would move it, dragging vendor/shared to 2.x
    # the first time.
    cfg["require_moves"] = {"vendor/shared": "2.0.0"}
    run = Run(tmp_path, "mode:\n  strategy: require\n  max_bump: minor\n", cfg)

    assert len(run.calls("require")) == 2
    assert run.files_unchanged()
    assert run.resolved() == set()
    entry = run.skipped()["vendor/pinned"]
    assert entry["reason"] == "require-failed"
    assert "vendor/shared 1.0.0 -> 2.0.0 (major)" in entry["justification"]


def test_exclude_packages_still_enforced_by_lock_guard(tmp_path):
    cfg = {**APP_ADVISORY, "w_moves": {"vendor/shared": "1.0.1"}}
    run = Run(tmp_path, "filters:\n  exclude_packages: ['vendor/shared']\n", cfg)
    payload = run.payload

    assert run.lock_versions()["vendor/shared"] == "1.0.0"
    assert run.resolved() == {"vendor/app"}
    assert any(
        "Kept filters.exclude_packages unchanged" in w and "vendor/shared 1.0.0 -> 1.0.1" in w
        for w in payload["warnings"]
    )


# --- mode.include_dev ------------------------------------------------------------------
DEV_ADVISORY = {"fixed": {"vendor/devlib": "3.0.1"}, "advisories": {"vendor/devlib": "high"}}


def test_include_dev_false_by_default_skips_dev_only_findings(tmp_path):
    run = Run(tmp_path, "", DEV_ADVISORY)
    payload = run.payload

    assert all("--no-dev" in call for call in run.calls("audit"))
    assert run.calls("update") == []
    assert run.resolved() == set()
    assert payload["summary"]["unresolved"] == []
    assert run.lock_versions()["vendor/devlib"] == "3.0.0"


def test_include_dev_true_remediates_dev_findings_through_dev_root(tmp_path):
    run = Run(tmp_path, "mode:\n  include_dev: true\n", DEV_ADVISORY)

    assert all("--no-dev" not in call for call in run.calls("audit"))
    update = run.calls("update")[0]
    assert "vendor/devtool" in update, "require-dev root is the parent target"
    assert run.resolved() == {"vendor/devlib"}
    mapping = run.payload["parent_mappings"][0]
    assert mapping["chosen_parent"] == "vendor/devtool"


def test_prod_finding_never_targets_dev_root_without_include_dev(tmp_path):
    lock = _lock(
        [("vendor/app", "1.0.0", ["vendor/shared"]), ("vendor/shared", "1.0.0", [])],
        [("vendor/devtool", "3.0.0", ["vendor/shared"])],
    )
    cfg = {"fixed": {"vendor/shared": "1.0.1"}, "advisories": {"vendor/shared": "high"}}
    run = Run(tmp_path, "", cfg, lock=lock)

    update = run.calls("update")[0]
    assert "vendor/app" in update and "vendor/devtool" not in update
    assert run.resolved() == {"vendor/shared"}


# --- audit verification -------------------------------------------------------------
FAILURE_MODES = [
    "timeout",
    "transport",
    "empty",
    "malformed",
    "structure",
    "advisories-type",
    "vulnerable-without-advisories",
]


@pytest.mark.parametrize("mode", FAILURE_MODES)
def test_failed_initial_audit_is_never_clean(tmp_path, mode):
    cfg = {**APP_ADVISORY, "audit_fail": {"from": 1, "mode": mode}}
    run = Run(tmp_path, "", cfg)
    payload = run.payload

    assert payload["verification"]["status"] == "failed"
    assert payload["verification"]["errors"][0].startswith("Initial audit failed")
    assert run.calls("update") == []
    assert run.resolved() == set()
    assert run.files_unchanged()
    assert payload["pr"]["status"] == "verification-failed"
    assert any("Composer audit verification failed" in w for w in payload["warnings"])
    assert not any("stays blocked" in w for w in payload["warnings"]), "no PR, so nothing was recorded"
    summary = run.summary_path.read_text()
    assert "| Audit verification | Failed" in summary
    assert "did not detect any security advisories" not in summary


@pytest.mark.parametrize("mode", FAILURE_MODES)
def test_failed_final_audit_keeps_findings_and_discards_changes(tmp_path, mode):
    cfg = {**APP_ADVISORY, "audit_fail": {"from": 2, "mode": mode}}
    run = Run(tmp_path, "", cfg)
    payload = run.payload

    assert run.calls("update"), "remediation was attempted"
    assert payload["verification"]["status"] == "failed"
    assert payload["verification"]["errors"][0].startswith("Post-remediation audit failed")
    assert run.resolved() == set()
    assert [e["package"] for e in payload["summary"]["unresolved"]] == ["vendor/app"]
    assert run.files_unchanged(), "unverified lockfile changes are discarded"
    assert run.sentinel_commits() == []
    assert "No remediation was committed" in run.summary_path.read_text()


def test_valid_audit_exit_bitmask_is_supported(tmp_path):
    # Exit 3 (vulnerable + abandoned) before the fix and 2 (abandoned) after it.
    run = Run(tmp_path, "mode:\n  abandoned: report\n", {**APP_ADVISORY, "audit_bits": 2})
    payload = run.payload

    assert payload["verification"]["status"] == "passed"
    assert run.resolved() == {"vendor/app"}


def test_clean_audit_with_abandoned_bit_passes_without_findings(tmp_path):
    cfg = {"fixed": {}, "advisories": {}, "audit_bits": 2}
    run = Run(tmp_path, "", cfg)
    payload = run.payload

    assert payload["verification"]["status"] == "passed"
    assert payload["summary"]["resolved"] == []
    assert payload["summary"]["unresolved"] == []


# --- section-aware remediation under the lock guard (1.x) ---------------------------
def test_dev_root_require_fallback_stays_in_require_dev_within_max_bump(tmp_path):
    # composer update cannot move the require-dev root; the require fallback can,
    # but with -W it also drags its dependency across a minor line.
    cfg = {
        "fixed": {"vendor/devtool": "3.0.1"},
        "advisories": {"vendor/devtool": "high"},
        "show": ["3.0.0", "3.0.1", "3.1.0"],
        "require_only": ["vendor/devtool"],
        "w_moves": {"vendor/devlib": "3.1.0"},
    }
    run = Run(tmp_path, "mode:\n  strategy: require\n  max_bump: patch\n  include_dev: true\n", cfg)
    payload = run.payload

    requires = run.calls("require")
    assert [call[:2] for call in requires] == [["require", "--dev"], ["require", "--dev"]]
    assert "--update-with-all-dependencies" in requires[0]
    assert "--update-with-all-dependencies" not in requires[1], "retried without -W"
    assert run.lock_versions()["vendor/devlib"] == "3.0.0"
    assert run.lock_versions()["vendor/devtool"] == "3.0.1"
    manifest = json.loads((run.workspace / "composer.json").read_text())
    assert manifest["require-dev"]["vendor/devtool"] == "3.0.1"
    assert "vendor/devtool" not in manifest["require"]
    assert run.resolved() == {"vendor/devtool"}
    assert [e["section"] for e in payload["dependency_updates"] if e["package"] == "vendor/devtool"] == ["require-dev"]
    assert any("Kept composer.lock within policy" in w and "vendor/devlib" in w for w in payload["warnings"])
    assert run.sentinel_commits() == ["chore: apply composer security updates"]


TRANSITIVE = {
    "fixed": {"vendor/shared": "1.0.1"},
    "advisories": {"vendor/shared": "high"},
    "show": ["1.0.0", "1.0.1", "1.1.0", "2.0.0"],
    "require_only": ["vendor/shared"],
}


def test_transitive_parent_fallback_requires_parent_within_max_bump(tmp_path):
    run = Run(tmp_path, "mode:\n  strategy: require\n  max_bump: patch\n", TRANSITIVE)
    payload = run.payload

    assert [call[1] for call in run.calls("require")] == ["vendor/app:1.0.1"], "parent, never the transitive package"
    manifest = json.loads((run.workspace / "composer.json").read_text())
    assert manifest["require"]["vendor/app"] == "1.0.1"
    assert "vendor/shared" not in manifest["require"]
    assert run.resolved() == {"vendor/shared"}
    entry = payload["summary"]["resolved"][0]
    assert payload["parent_mappings"][0]["chosen_parent"] == "vendor/app"
    assert entry["package"] == "vendor/shared"
    assert payload["verification"]["status"] == "passed"


def test_transitive_parent_fallback_beyond_max_bump_is_rolled_back(tmp_path):
    # The -W require would also move an unrelated package to a new major.
    cfg = {**TRANSITIVE, "w_moves": {"vendor/pinned": "2.0.0"}}
    run = Run(tmp_path, "mode:\n  strategy: require\n  max_bump: minor\n", cfg)
    payload = run.payload

    requires = run.calls("require")
    assert requires[0][1] == "vendor/app:1.1.0"
    assert "--update-with-all-dependencies" not in requires[-1]
    assert (run.workspace / "composer.lock").read_bytes() == run.original["composer.lock"]
    manifest = json.loads((run.workspace / "composer.json").read_text())
    assert "vendor/shared" not in manifest["require"]
    assert run.resolved() == set()
    assert [e["package"] for e in payload["summary"]["unresolved"]] == ["vendor/shared"]
    assert run.sentinel_commits() == []


# --- valid empty lock lists ---------------------------------------------------------
@pytest.mark.parametrize(
    ("policy", "lock"),
    [
        ("", _lock([])),
        ("", _lock([], [("vendor/devtool", "3.0.0", [])])),
    ],
    ids=["empty-lock", "dev-only-lock-without-include-dev"],
)
def test_lock_without_auditable_packages_is_clean_without_auditing(tmp_path, policy, lock):
    run = Run(tmp_path, policy, {"fixed": {}, "advisories": {}}, lock=lock)
    payload = run.payload

    assert run.calls("audit") == [], "Composer prints no JSON for an empty lock"
    assert payload["verification"]["status"] == "passed"
    assert payload["summary"]["unresolved"] == []
    assert "lists no packages to audit" in run.result.stderr


def test_dev_only_lock_is_audited_with_include_dev(tmp_path):
    lock = _lock([], [("vendor/devtool", "3.0.0", [])])
    run = Run(tmp_path, "mode:\n  include_dev: true\n", {"fixed": {}, "advisories": {}}, lock=lock)

    assert len(run.calls("audit")) == 2
    assert run.payload["verification"]["status"] == "passed"


# --- malformed-lock audit guard ------------------------------------------------------
MALFORMED_LOCKS = {
    "missing-file": None,
    "not-json": "{not json",
    "not-an-object": "[]",
    "no-packages-section": "{}",
    "packages-empty-object": '{"packages": {}}',
    "packages-null": '{"packages": null}',
    "packages-false": '{"packages": false}',
    "packages-dev-empty-object": '{"packages": [], "packages-dev": {}}',
    "packages-dev-null": '{"packages": [], "packages-dev": null}',
    "empty-entry": '{"packages": [{}]}',
    "non-object-entry": '{"packages": ["vendor/app"]}',
    "empty-name": '{"packages": [{"name": " ", "version": "1.0.0"}]}',
    "non-string-name": '{"packages": [{"name": 7, "version": "1.0.0"}]}',
    "missing-version": '{"packages": [{"name": "vendor/app"}]}',
    "non-string-version": '{"packages": [{"name": "vendor/app", "version": 1}]}',
    "bad-dev-entry": '{"packages": [], "packages-dev": [{"name": "vendor/devtool"}]}',
    "duplicate-package": (
        '{"packages": [{"name": "vendor/app", "version": "1.0.0"}],'
        ' "packages-dev": [{"name": "Vendor/App", "version": "1.0.0"}]}'
    ),
    "bad-source": '{"packages": [{"name": "vendor/app", "version": "1.0.0", "source": "git"}]}',
}


@pytest.mark.parametrize("lock", list(MALFORMED_LOCKS.values()), ids=list(MALFORMED_LOCKS))
def test_malformed_lock_fails_verification_without_auditing(tmp_path, lock):
    run = Run(tmp_path, "", APP_ADVISORY, lock=lock)
    payload = run.payload

    verification = payload["verification"]
    assert verification["status"] == "failed"
    assert verification["errors"][0].startswith("Initial audit failed: composer.lock")
    assert run.calls("audit") == [], "invalid lock data is rejected before Composer runs"
    assert run.calls("update") == [] and run.calls("require") == []
    assert payload["pr"]["status"] == "verification-failed"
    assert payload["summary"]["resolved"] == []
    assert run.files_unchanged()
    assert run.sentinel_commits() == []
    summary = run.summary_path.read_text()
    assert "| Audit verification | Failed" in summary
    assert "did not detect any security advisories" not in summary


@pytest.mark.parametrize(
    ("policy", "lock"),
    [
        ("", '{"packages": []}'),
        ("", '{"packages": [], "packages-dev": []}'),
        ("", '{"packages": [], "packages-dev": [{"name": "vendor/devtool", "version": "3.0.0"}]}'),
        (
            "",
            '{"packages": [{"name": "vendor/app", "version": "1.0.0", "source": null,'
            ' "dist": {"reference": null}}], "packages-dev": []}',
        ),
    ],
    ids=["packages-only", "both-empty", "dev-only-without-include-dev", "null-source-and-reference"],
)
def test_valid_minimal_locks_still_verify(tmp_path, policy, lock):
    run = Run(tmp_path, policy, {"fixed": {}, "advisories": {}}, lock=lock)
    payload = run.payload

    assert payload["verification"]["status"] == "passed"
    assert payload["summary"]["unresolved"] == []
