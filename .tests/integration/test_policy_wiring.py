"""End-to-end checks that policy keys change what Sentinel does (issue #39)."""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"
FIXTURES = Path(__file__).parent / "fixtures"

BASE_POLICY = """
production:
  branch: main
runtime:
  php:
    version: '8.3'
"""

# vendor/high-a: high severity, fixed by `composer update`.
# vendor/low-b: low severity, fixed by `composer update`.
# vendor/pinned-c: high severity, only fixed by `composer require` (constraint bump).
FAKE_COMPOSER = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
log_path = Path(os.environ["FAKE_COMPOSER_LOG"])
log = json.loads(log_path.read_text())
log.append(args)
log_path.write_text(json.dumps(log))
lock_path = Path.cwd() / "composer.lock"
FIXED = {"vendor/high-a": "1.0.1", "vendor/low-b": "2.0.1", "vendor/pinned-c": "3.0.1"}

if args == ["--version"]:
    print("Composer version 2.8.0"); sys.exit(0)
if args[:1] == ["show"]:
    print(json.dumps({"versions": ["3.0.0", "3.0.1"]})); sys.exit(0)
lock = json.loads(lock_path.read_text())
versions = {p["name"]: p["version"] for p in lock["packages"]}
if args[:1] == ["audit"]:
    severities = {"vendor/high-a": ["high"], "vendor/low-b": ["low"], "vendor/pinned-c": ["high"]}
    if os.environ.get("FAKE_LOW_THEN_CRITICAL"):
        severities["vendor/low-b"] = ["low", "critical"]
    out = {"advisories": {}}
    # Mimic a project with audit.abandoned=ignore unless the CLI overrides it.
    if not os.environ.get("FAKE_PROJECT_ABANDONED_IGNORE") or "--abandoned=report" in args:
        out["abandoned"] = {"vendor/old-d": "vendor/new-d"}
    for name, levels in severities.items():
        if versions.get(name) != FIXED[name]:
            out["advisories"][name] = [
                {"advisoryId": f"GHSA-{name.split('/')[1]}-{i}", "severity": level, "title": name}
                for i, level in enumerate(levels)
            ]
    code = (1 if out["advisories"] else 0) | (2 if out.get("abandoned") else 0)
    print(json.dumps(out)); sys.exit(code)
if args[:1] in (["update"], ["require"]):
    targets = [a.split(":")[0] for a in args[1:] if "/" in a]
    for pkg in lock["packages"]:
        if pkg["name"] in targets and (args[0] == "require" or pkg["name"] != "vendor/pinned-c"):
            pkg["version"] = FIXED[pkg["name"]]
        # -W lets Composer move shared dependencies such as vendor/old-d.
        all_deps = {"--with-all-dependencies", "--update-with-all-dependencies"} & set(args)
        if pkg["name"] == "vendor/old-d" and all_deps and os.environ.get("FAKE_W_MOVES_OLD_D"):
            pkg["version"] = "4.0.1"
    lock_path.write_text(json.dumps(lock)); sys.exit(0)
sys.exit(0)
"""


def _workspace(tmp_path: Path, policy_body: str, base: str = BASE_POLICY) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".github").mkdir()
    (workspace / ".github" / "composer-sentinel-settings.yml").write_text(
        base + policy_body, encoding="utf-8"
    )
    names = ["vendor/high-a", "vendor/low-b", "vendor/pinned-c", "vendor/old-d"]
    (workspace / "composer.json").write_text(
        json.dumps({"require": {name: "^1.0" for name in names}}), encoding="utf-8"
    )
    (workspace / "composer.lock").write_text(
        json.dumps(
            {
                "packages": [
                    {"name": "vendor/high-a", "version": "1.0.0"},
                    {"name": "vendor/low-b", "version": "2.0.0"},
                    {"name": "vendor/pinned-c", "version": "3.0.0"},
                    {"name": "vendor/old-d", "version": "4.0.0"},
                ],
                "packages-dev": [],
            }
        ),
        encoding="utf-8",
    )

    def git(*args, cwd=workspace):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)

    git("init", "-b", "main")
    git("config", "user.name", "Test User")
    git("config", "user.email", "test@example.com")
    git("add", ".")
    git("commit", "-m", "fixture")
    remote = tmp_path / "origin.git"
    git("init", "--bare", str(remote), cwd=tmp_path)
    git("remote", "add", "origin", str(remote))
    git("push", "-u", "origin", "main")
    return workspace


def _run(
    tmp_path: Path,
    policy_body: str,
    command: str = "sentinel",
    base: str = BASE_POLICY,
    extra_env: dict = None,
):
    workspace = _workspace(tmp_path, policy_body, base=base)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    composer = bin_dir / "composer"
    composer.write_text(FAKE_COMPOSER, encoding="utf-8")
    composer.chmod(0o755)
    log_path = tmp_path / "composer-log.json"
    log_path.write_text("[]", encoding="utf-8")
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if not k.startswith("INPUT_") and k not in {"GITHUB_TOKEN", "SENTINEL_POLICY_VALIDATION"}
        },
        **(extra_env or {}),
        "GITHUB_WORKSPACE": str(workspace),
        "GITHUB_REPOSITORY": "truecms/example",
        "GITHUB_RUN_ID": "3901",
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "FAKE_COMPOSER_LOG": str(log_path),
        "SENTINEL_SKIP_RUNTIME_INSTALL": "1",
    }
    result = subprocess.run(
        [str(ENTRYPOINT), command],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    log = json.loads(log_path.read_text(encoding="utf-8"))
    return result, log


def _payload(result) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout[result.stdout.find("{"):])


def _updated_packages(log) -> set:
    return {arg for entry in log if entry[:1] in (["update"], ["require"]) for arg in entry if "/" in arg}


# --- schema validation -----------------------------------------------------------
@pytest.mark.parametrize(
    "extra_env",
    [{"SENTINEL_POLICY_VALIDATION": "error"}, {"INPUT_POLICY_VALIDATION": "error"}],
)
@pytest.mark.parametrize("command", ["sentinel", "automerge", "sync"])
def test_error_mode_invalid_policy_fails_with_annotation(tmp_path, command, extra_env):
    result, log = _run(tmp_path, "mode:\n  min_severity: severe\n", command=command, extra_env=extra_env)

    assert result.returncode == 78
    assert "::error::Policy validation error at mode/min_severity" in result.stderr
    assert log == []  # nothing ran


def test_warn_mode_is_default_and_run_continues_with_defaults(tmp_path):
    # Keys removed in #49, invalid values, and missing runtime/production keys.
    legacy_policy = """
mode:
  strategy: lock-only
  min_severity: severe
self_update:
  enabled: true
sync:
  enable: true
"""
    result, log = _run(tmp_path, legacy_policy, base="")
    payload = _payload(result)

    stderr = result.stderr
    assert "::error::" not in stderr
    for location in ("runtime/php/version", "production/branch", "mode/strategy", "mode/min_severity", "<root>"):
        assert f"::warning::Policy validation error at {location}" in stderr, location
    assert "'self_update'" in stderr and "'sync'" in stderr
    assert stderr.count("will fail the run starting in the next minor/major release") == 1

    # Previous behaviour: every advisory remediated, composer require fallback still used.
    resolved = {entry["package"] for entry in payload["summary"]["resolved"]}
    assert resolved == {"vendor/high-a", "vendor/low-b", "vendor/pinned-c"}
    assert any(entry[:1] == ["require"] for entry in log)
    assert payload["pr"]["base"] == "main"


def test_warn_mode_with_runtime_extensions_still_runs(tmp_path):
    base = "production:\n  branch: main\nruntime:\n  php:\n    version: '8.3'\n    extensions: [gd]\n"
    result, _ = _run(tmp_path, "", base=base)
    payload = _payload(result)

    assert "::warning::Policy validation error at runtime/php" in result.stderr
    assert payload["summary"]["resolved"]


def test_valid_policy_emits_no_validation_warnings(tmp_path):
    result, _ = _run(tmp_path, "")
    _payload(result)

    assert "Policy validation error" not in result.stderr
    assert "next minor/major release" not in result.stderr


# --- mode.min_severity -------------------------------------------------------------
def test_min_severity_skips_low_advisories(tmp_path):
    result, log = _run(tmp_path, "mode:\n  min_severity: high\n")
    payload = _payload(result)

    resolved = {entry["package"] for entry in payload["summary"]["resolved"]}
    assert "vendor/high-a" in resolved
    skipped = {entry["package"]: entry["reason"] for entry in payload["summary"]["skipped"]}
    assert skipped == {"vendor/low-b": "below-min-severity"}
    assert "vendor/low-b" not in _updated_packages(log)
    assert all(item["package"] != "vendor/low-b" for item in payload["unknown_severity"]["items"])


def test_min_severity_uses_highest_advisory_of_a_package(tmp_path):
    # vendor/low-b reports a low advisory first and a critical one second.
    result, log = _run(
        tmp_path, "mode:\n  min_severity: high\n", extra_env={"FAKE_LOW_THEN_CRITICAL": "1"}
    )
    payload = _payload(result)

    assert "vendor/low-b" in _updated_packages(log)
    assert "vendor/low-b" in {entry["package"] for entry in payload["summary"]["resolved"]}
    assert not any(entry["reason"] == "below-min-severity" for entry in payload["summary"]["skipped"])


def test_without_min_severity_low_advisories_are_remediated(tmp_path):
    result, log = _run(tmp_path, "")
    payload = _payload(result)

    assert "vendor/low-b" in {entry["package"] for entry in payload["summary"]["resolved"]}
    assert "vendor/low-b" in _updated_packages(log)


# --- filters.* ---------------------------------------------------------------------
def test_exclude_packages_prevents_update(tmp_path):
    result, log = _run(tmp_path, "filters:\n  exclude_packages: ['vendor/high-*']\n")
    payload = _payload(result)

    assert "vendor/high-a" not in _updated_packages(log)
    skipped = {entry["package"]: entry["reason"] for entry in payload["summary"]["skipped"]}
    assert skipped.get("vendor/high-a") == "excluded-package"


def test_exclude_packages_survive_with_all_dependencies(tmp_path):
    result, log = _run(
        tmp_path,
        "filters:\n  exclude_packages: ['vendor/old-d']\n",
        extra_env={"FAKE_W_MOVES_OLD_D": "1"},
    )
    payload = _payload(result)

    lock = json.loads((tmp_path / "workspace" / "composer.lock").read_text(encoding="utf-8"))
    assert {p["name"]: p["version"] for p in lock["packages"]}["vendor/old-d"] == "4.0.0"
    updates = [entry for entry in log if entry[:1] == ["update"]]
    assert "--with-all-dependencies" in updates[0]
    assert "--with-all-dependencies" not in updates[1]
    assert "vendor/high-a" in {entry["package"] for entry in payload["summary"]["resolved"]}
    assert any("vendor/old-d 4.0.0 -> 4.0.1" in w for w in payload["warnings"])


def test_only_packages_limits_update(tmp_path):
    result, log = _run(tmp_path, "filters:\n  only_packages: ['vendor/low-b']\n")
    payload = _payload(result)

    assert _updated_packages(log) == {"vendor/low-b"}
    assert [entry["package"] for entry in payload["summary"]["resolved"]] == ["vendor/low-b"]


# --- mode.strategy -----------------------------------------------------------------
def test_strategy_require_falls_back_to_composer_require(tmp_path):
    result, log = _run(tmp_path, "mode:\n  strategy: require\n")
    payload = _payload(result)

    assert any(entry[:1] == ["require"] for entry in log)
    assert "vendor/pinned-c" in {entry["package"] for entry in payload["summary"]["resolved"]}


def test_strategy_update_never_touches_composer_json_constraints(tmp_path):
    result, log = _run(tmp_path, "mode:\n  strategy: update\n")
    payload = _payload(result)

    assert not any(entry[:1] == ["require"] for entry in log)
    assert "vendor/pinned-c" in {item["package"] for item in payload["unknown_severity"]["items"]}


# --- mode.abandoned ----------------------------------------------------------------
def test_abandoned_report_warns(tmp_path):
    result, _ = _run(tmp_path, "mode:\n  abandoned: report\n")
    payload = _payload(result)

    assert any("vendor/old-d (replacement: vendor/new-d)" in w for w in payload["warnings"])


def test_abandoned_report_overrides_project_audit_setting(tmp_path):
    result, log = _run(
        tmp_path, "mode:\n  abandoned: report\n", extra_env={"FAKE_PROJECT_ABANDONED_IGNORE": "1"}
    )
    payload = _payload(result)

    assert all("--abandoned=report" in entry for entry in log if entry[:1] == ["audit"])
    assert any("vendor/old-d (replacement: vendor/new-d)" in w for w in payload["warnings"])


def test_abandoned_ignore_is_silent(tmp_path):
    result, _ = _run(tmp_path, "mode:\n  abandoned: ignore\n")
    payload = _payload(result)

    assert not any("Abandoned" in w for w in payload["warnings"])


def test_abandoned_fail_exits_non_zero(tmp_path):
    result, _ = _run(tmp_path, "mode:\n  abandoned: fail\n")

    assert result.returncode == 1
    assert "::error::Abandoned packages detected" in result.stderr
    assert json.loads(result.stdout[result.stdout.find("{"):])["pr"]


# --- request-mode wiring (sentinel.sh consumes policy-derived request fields) ------
def _run_request(tmp_path, overrides: dict):
    request = json.loads((FIXTURES / "unknown-severity-run.json").read_text(encoding="utf-8"))
    request.update(overrides)
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_WORKSPACE"}
    return subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(request_path)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def test_pr_title_from_policy_overrides_generated_title(tmp_path):
    result = _run_request(tmp_path, {"pr_settings": {"title": "deps: weekly security", "labels": [], "draft": False}})
    payload = _payload(result)

    assert payload["pr"]["title"] == "deps: weekly security"


def test_unknown_severity_create_issue_false_suppresses_escalation(tmp_path):
    result = _run_request(tmp_path, {"unknown_severity_policy": {"create_issue": False}})
    payload = _payload(result)

    rollup = payload["unknown_severity"]
    assert rollup["create_issue"] is False
    assert rollup["issue_number"] == 0
    assert rollup["issue_request"] is None
    assert any("disabled by policy" in w for w in payload["warnings"])


def test_unknown_severity_settings_flow_into_issue_request(tmp_path):
    result = _run_request(
        tmp_path,
        {"unknown_severity_policy": {"labels": ["team:secops"], "assignees": ["alice"], "owner": "@secops"}},
    )
    payload = _payload(result)

    issue_request = payload["unknown_severity"]["issue_request"]
    assert issue_request["policy"]["unknown_severity"] == {
        "labels": ["team:secops"],
        "assignees": ["alice"],
        "owner": "@secops",
    }
    assert issue_request["packages"][0]["package"] == "vendor/legacy-lib"
