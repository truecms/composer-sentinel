"""End-to-end reporting checks for multi-advisory packages (issue #38)."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"
SENTINEL = ROOT / "src" / "sentinel.sh"

FAKE_COMPOSER = """#!/usr/bin/env python3
import json
import sys
from pathlib import Path

cwd = Path.cwd()
args = sys.argv[1:]
lock_path = cwd / "composer.lock"

if args == ["--version"]:
    print("Composer version 2.8.0")
    sys.exit(0)

if args and args[0] == "audit":
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    versions = {p["name"]: p["version"] for p in lock.get("packages", [])}
    advisories = {}
    if versions.get("vendor/runtime-root") != "1.2.4":
        advisories["vendor/runtime-root"] = [
            {
                "advisoryId": "GHSA-rt-low",
                "severity": "low",
                "title": "Low runtime advisory",
                "affectedVersions": "<1.2.4",
                "cve": "CVE-2026-0001",
                "link": "https://example.com/rt-low",
            },
            {
                "advisoryId": "GHSA-rt-crit",
                "severity": "critical",
                "title": "Critical runtime advisory",
                "affectedVersions": ">=1.0.0,<1.2.4",
                "cve": "CVE-2026-0002",
                "link": "https://example.com/rt-crit",
            },
        ]
    advisories["vendor/orphan-known"] = [
        {
            "advisoryId": "GHSA-ok-high",
            "severity": "high",
            "title": "High orphan advisory",
            "affectedVersions": "<9.0.0",
        }
    ]
    advisories["vendor/orphan-unknown"] = {
        "0": {
            "advisoryId": "GHSA-ou-none",
            "severity": None,
            "title": "Unrated orphan advisory",
            "affectedVersions": "<9.0.0",
        }
    }
    print(json.dumps({"advisories": advisories}))
    sys.exit(1)

if args and args[0] == "update":
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if "vendor/runtime-root" in args:
        for pkg in lock["packages"]:
            if pkg["name"] == "vendor/runtime-root":
                pkg["version"] = "1.2.4"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    print("Updated")
    sys.exit(0)

if args[:1] == ["show"]:
    print(json.dumps({"versions": []}))
    sys.exit(0)

sys.exit(0)
"""


def _write_fake_tools(bin_dir: Path) -> None:
    composer = bin_dir / "composer"
    composer.write_text(FAKE_COMPOSER, encoding="utf-8")
    composer.chmod(0o755)
    php = bin_dir / "php"
    php.write_text('#!/usr/bin/env bash\necho "PHP 8.3.30 (cli)"\n', encoding="utf-8")
    php.chmod(0o755)
    alternatives = bin_dir / "update-alternatives"
    alternatives.write_text(
        '#!/usr/bin/env bash\n[[ "$1" == "--list" ]] && echo /usr/bin/php\nexit 0\n',
        encoding="utf-8",
    )
    alternatives.chmod(0o755)


def _git(workspace: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=workspace, check=True, capture_output=True, text=True)


def _write_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _git(workspace, "init")
    _git(workspace, "checkout", "-b", "main")
    _git(workspace, "config", "user.name", "Test User")
    _git(workspace, "config", "user.email", "test@example.com")
    policy = workspace / ".github" / "composer-sentinel-settings.yml"
    policy.parent.mkdir(parents=True)
    policy.write_text(
        "mode:\n  strategy: require\n  max_bump: patch\n  include_dev: false\npr:\n  base: main\n",
        encoding="utf-8",
    )
    (workspace / "composer.json").write_text(
        json.dumps({"name": "example/project", "require": {"php": "^8.3", "vendor/runtime-root": "^1.2"}}),
        encoding="utf-8",
    )
    (workspace / "composer.lock").write_text(
        json.dumps(
            {
                "packages": [
                    {"name": "vendor/runtime-root", "version": "1.2.3", "require": {}},
                    {"name": "vendor/orphan-known", "version": "1.0.0", "require": {}},
                    {"name": "vendor/orphan-unknown", "version": "1.0.0", "require": {}},
                ],
                "packages-dev": [],
            }
        ),
        encoding="utf-8",
    )
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-m", "Initial fixture")
    remote = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True, text=True)
    _git(workspace, "remote", "add", "origin", str(remote))
    _git(workspace, "push", "-u", "origin", "main")
    return workspace


def _run_entrypoint(tmp_path: Path) -> dict:
    workspace = _write_workspace(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_tools(bin_dir)
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GITHUB_TOKEN", "COMPOSER_SENTINEL_TOKEN"}
    }
    env.update(
        {
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_REPOSITORY": "truecms/example",
            "GITHUB_RUN_ID": "3801",
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
            "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
            "SENTINEL_SKIP_RUNTIME_INSTALL": "1",
        }
    )
    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_multi_advisory_package_reports_each_advisory(tmp_path):
    payload = _run_entrypoint(tmp_path)

    resolved = payload["summary"]["resolved"]
    assert sorted((e["package"], e["advisory_id"], e["severity"]) for e in resolved) == [
        ("vendor/runtime-root", "GHSA-rt-crit", "critical"),
        ("vendor/runtime-root", "GHSA-rt-low", "low"),
    ]
    assert {e["to_version"] for e in resolved} == {"1.2.4"}

    updates = payload["dependency_updates"]
    assert len(updates) == 1, updates
    assert sorted(updates[0]["advisories"]) == ["GHSA-rt-crit", "GHSA-rt-low"]
    assert updates[0]["severity"] == "critical"
    assert payload["pr"]["title"] == "sec: vendor/runtime-root -> 1.2.4"


def test_unresolved_and_unknown_severity_are_reported_separately(tmp_path):
    payload = _run_entrypoint(tmp_path)

    unresolved = payload["summary"]["unresolved"]
    assert [(e["package"], e["advisory_id"], e["severity"]) for e in unresolved] == [
        ("vendor/orphan-known", "GHSA-ok-high", "high"),
    ]
    unknown = payload["unknown_severity"]["items"]
    assert [(e["package"], e["advisory_id"]) for e in unknown] == [
        ("vendor/orphan-unknown", "GHSA-ou-none"),
    ]
    # No token: nothing was escalated and no identifiers are invented.
    assert payload["unknown_severity"]["issue_number"] is None
    assert payload["pr"]["number"] is None

    warnings = payload["warnings"]
    assert any("1 advisory remain unresolved" in w for w in warnings), warnings
    assert any("1 unknown severity advisory detected" in w for w in warnings), warnings
    assert not any("escalation issue updated" in w for w in warnings), warnings

    summary_text = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| Unresolved advisories | 1 advisory |" in summary_text
    assert "| Unknown severity | 1 advisory |" in summary_text


def test_parent_mappings_and_remediation_warnings_reach_payload(tmp_path):
    payload = _run_entrypoint(tmp_path)

    mappings = payload.get("parent_mappings")
    assert mappings, payload
    assert any(
        m["vulnerable"] == "vendor/runtime-root" and m["chosen_parent"] == "vendor/runtime-root"
        for m in mappings
    ), mappings

    warnings = payload["warnings"]
    for pkg in ("vendor/orphan-known", "vendor/orphan-unknown"):
        assert any(f"No safe remediation target inferred for {pkg}" in w for w in warnings), warnings


def test_non_sec_existing_title_does_not_crash(tmp_path):
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "repo": "truecms/example",
                "run_id": "3802",
                "production_branch": "main",
                "durable_pr": {"branch": "deps/example", "title": "chore: deps"},
                "composer_audit": {"advisories": [], "unknown": []},
            }
        ),
        encoding="utf-8",
    )
    env = {**os.environ, "SENTINEL_SKIP_RUNTIME_INSTALL": "1"}
    env.pop("GITHUB_TOKEN", None)
    result = subprocess.run(
        [str(SENTINEL), "--request", str(request), "--output", "json"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert any("`sec:` prefix" in w for w in payload["warnings"]), payload["warnings"]
    assert payload["pr"]["number"] is None
