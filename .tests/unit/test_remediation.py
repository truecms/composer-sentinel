import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import remediation  # noqa: E402


def test_build_audit_args_respects_include_dev():
    assert remediation.build_audit_args(include_dev=False) == ["--no-dev"]
    assert remediation.build_audit_args(include_dev=False, locked=True) == ["--no-dev", "--locked"]
    assert remediation.build_audit_args(include_dev=True) == []
    assert remediation.build_audit_args(include_dev=True, locked=True) == ["--locked"]


def test_build_revdep_graph_ignores_lockfile_package_require_dev_edges():
    lock_data = {
        "packages": [],
        "packages-dev": [
            {
                "name": "behat/behat",
                "require-dev": {
                    "phpunit/phpunit": "^9.6",
                },
            },
            {
                "name": "drupal/core-dev",
                "require": {
                    "phpunit/phpunit": "^9.6.13",
                },
            },
            {
                "name": "phpunit/phpunit",
                "require": {},
            },
        ],
    }

    graph, sections = remediation.build_revdep_graph_from_lock(lock_data)

    assert graph["phpunit/phpunit"] == {"drupal/core-dev"}
    assert sections["behat/behat"] == "require-dev"
    assert sections["drupal/core-dev"] == "require-dev"


def test_resolve_remediation_targets_supports_mixed_runtime_and_dev_roots():
    revdep = {
        "shared/vuln": {"vendor/runtime-root", "vendor/dev-root"},
    }
    package_sections = {
        "vendor/runtime-root": "require",
        "vendor/dev-root": "require-dev",
    }

    targets = remediation.resolve_remediation_targets(
        "shared/vuln",
        roots_req={"vendor/runtime-root"},
        roots_dev={"vendor/dev-root"},
        revdep=revdep,
        package_sections=package_sections,
        include_dev=True,
    )

    assert targets == [
        {
            "advisory_package": "shared/vuln",
            "target_package": "vendor/dev-root",
            "section": "require-dev",
            "reason": "nearest-root-parent",
        },
        {
            "advisory_package": "shared/vuln",
            "target_package": "vendor/runtime-root",
            "section": "require",
            "reason": "nearest-root-parent",
        },
    ]


def test_resolve_remediation_targets_filters_dev_roots_when_include_dev_is_false():
    revdep = {
        "shared/vuln": {"vendor/runtime-root", "vendor/dev-root"},
    }
    package_sections = {
        "vendor/runtime-root": "require",
        "vendor/dev-root": "require-dev",
    }

    targets = remediation.resolve_remediation_targets(
        "shared/vuln",
        roots_req={"vendor/runtime-root"},
        roots_dev={"vendor/dev-root"},
        revdep=revdep,
        package_sections=package_sections,
        include_dev=False,
    )

    assert targets == [
        {
            "advisory_package": "shared/vuln",
            "target_package": "vendor/runtime-root",
            "section": "require",
            "reason": "nearest-root-parent",
        }
    ]


def test_build_require_command_uses_dev_flag_for_require_dev_targets():
    assert remediation.build_require_command("vendor/runtime-root", "1.2.3", "require") == [
        "composer",
        "require",
        "vendor/runtime-root:1.2.3",
        "--update-with-all-dependencies",
        "--no-install",
        "--no-interaction",
        "--no-progress",
        "--no-scripts",
        "--no-plugins",
    ]
    assert remediation.build_require_command("vendor/dev-root", "4.5.6", "require-dev") == [
        "composer",
        "require",
        "--dev",
        "vendor/dev-root:4.5.6",
        "--update-with-all-dependencies",
        "--no-install",
        "--no-interaction",
        "--no-progress",
        "--no-scripts",
        "--no-plugins",
    ]
