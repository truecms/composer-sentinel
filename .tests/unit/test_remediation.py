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


def test_parse_version_tolerates_non_strict_versions():
    assert remediation.parse_version("v1.2.3") == remediation.parse_version("1.2.3")
    assert remediation.parse_version("1.2") == remediation.parse_version("1.2.0.0")
    assert remediation.parse_version("1.2.3.4") > remediation.parse_version("1.2.3")
    assert remediation.parse_version("2.0.0-RC1") < remediation.parse_version("2.0.0")
    assert remediation.parse_version("2.0.0-beta2") < remediation.parse_version("2.0.0-RC1")
    assert remediation.parse_version("dev-main") is None
    assert remediation.parse_version("1.x-dev") is None


def test_select_target_version_prefers_lowest_fixing_version():
    available = ["1.2.3", "1.2.4", "1.2.5", "1.2.6", "1.3.0", "2.0.0"]

    # Lowest version outside the affected range, not the highest permitted.
    assert (
        remediation.select_target_version(
            "1.2.3", available, "minor", affected=[">=1.0.0,<1.2.5"]
        )
        == "1.2.5"
    )
    # Multiple advisories: must escape every affected range.
    assert (
        remediation.select_target_version(
            "1.2.3", available, "minor", affected=["<1.2.5", ">=1.2.5,<1.2.6|>=2.0,<2.0.1"]
        )
        == "1.2.6"
    )
    # Patched constraint form.
    assert (
        remediation.select_target_version("1.2.3", available, "minor", patched=[">=1.3.0"])
        == "1.3.0"
    )


def test_select_target_version_respects_max_bump_when_fix_is_out_of_range():
    available = ["1.2.4", "1.3.0", "2.0.0"]

    assert (
        remediation.select_target_version("1.2.3", available, "patch", affected=["<1.3.0"])
        is None
    )
    assert (
        remediation.select_target_version("1.2.3", available, "minor", affected=["<1.3.0"])
        == "1.3.0"
    )
    assert (
        remediation.select_target_version("1.2.3", available, "major", affected=["^1.0"])
        == "2.0.0"
    )


def test_select_target_version_handles_prefixed_four_part_and_prerelease_versions():
    assert (
        remediation.select_target_version(
            "v1.2.3", ["v1.2.4", "v1.2.5", "1.2.x-dev"], "patch", affected=["<1.2.5"]
        )
        == "v1.2.5"
    )
    assert (
        remediation.select_target_version(
            "8.1.2.0", ["8.1.2.1", "8.1.2.2", "8.1.3.0"], "patch", affected=["<8.1.2.2"]
        )
        == "8.1.2.2"
    )
    # Pre-releases are ignored for a stable current version...
    assert (
        remediation.select_target_version(
            "1.2.3", ["1.2.4-beta1", "1.2.4"], "patch", affected=["<1.2.4-beta1"]
        )
        == "1.2.4"
    )
    # ...but considered when the project already runs a pre-release.
    assert (
        remediation.select_target_version(
            "2.0.0-alpha1", ["2.0.0-beta1", "2.0.0"], "patch", affected=["<2.0.0-beta1"]
        )
        == "2.0.0-beta1"
    )


def test_select_target_version_falls_back_to_highest_without_range_data():
    available = ["1.2.4", "1.2.5", "1.3.0"]

    assert remediation.select_target_version("1.2.3", available, "patch") == "1.2.5"
    assert (
        remediation.select_target_version(
            "1.2.3", available, "patch", affected=["not a constraint"]
        )
        == "1.2.5"
    )
    assert remediation.select_target_version("dev-main", available, "patch") is None


def test_parse_constraint_supports_common_composer_syntax():
    v = remediation.parse_version
    caret = remediation.parse_constraint("^1.2")
    assert remediation.constraint_matches(v("1.9.0"), caret)
    assert not remediation.constraint_matches(v("2.0.0"), caret)
    tilde = remediation.parse_constraint("~1.2.3")
    assert remediation.constraint_matches(v("1.2.9"), tilde)
    assert not remediation.constraint_matches(v("1.3.0"), tilde)
    wildcard = remediation.parse_constraint("1.2.*")
    assert remediation.constraint_matches(v("1.2.7"), wildcard)
    assert not remediation.constraint_matches(v("1.3.0"), wildcard)
    hyphen = remediation.parse_constraint("1.0 - 1.5")
    assert remediation.constraint_matches(v("1.5.0"), hyphen)
    spaced = remediation.parse_constraint(">= 1.0 < 1.4 || >=2.0,<2.1")
    assert remediation.constraint_matches(v("2.0.5"), spaced)
    assert not remediation.constraint_matches(v("1.4.0"), spaced)


def test_parse_constraint_expands_partial_hyphen_upper_bounds():
    v = remediation.parse_version
    minor = remediation.parse_constraint("1.0 - 1.5")
    assert remediation.constraint_matches(v("1.5.9"), minor)
    assert not remediation.constraint_matches(v("1.6.0"), minor)
    major = remediation.parse_constraint("1.0 - 1")
    assert remediation.constraint_matches(v("1.9.9"), major)
    assert not remediation.constraint_matches(v("2.0.0"), major)
    full = remediation.parse_constraint("1.0 - 1.5.0")
    assert remediation.constraint_matches(v("1.5.0"), full)
    assert not remediation.constraint_matches(v("1.5.1"), full)
    # An advisory affecting the whole 1.5 series must not pick 1.5.x.
    assert (
        remediation.select_target_version(
            "1.5.0", ["1.5.1", "1.5.2", "1.6.0"], "minor", affected=["1.0 - 1.5"]
        )
        == "1.6.0"
    )
