import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lock_policy import (  # noqa: E402
    LockedPackage,
    change_allowed,
    classify_change,
    dev_only_packages,
    load_locked_packages,
    lock_violations,
)


def pkg(version, reference="", dev=False):
    return LockedPackage(version=version, reference=reference, dev=dev)


def test_classify_change():
    assert classify_change(pkg("1.0.0"), pkg("1.0.0")) is None
    assert classify_change(pkg("1.0.0"), pkg("1.0.9")) == "patch"
    assert classify_change(pkg("v1.0.0"), pkg("1.0.0.1")) == "patch"
    assert classify_change(pkg("1.0.0"), pkg("1.1.0")) == "minor"
    assert classify_change(pkg("1.4.0"), pkg("2.0.0")) == "major"
    assert classify_change(pkg("2.0.0"), pkg("1.9.0")) == "major", "downgrades are classified too"
    assert classify_change(None, pkg("1.0.0")) == "added"
    assert classify_change(pkg("1.0.0"), None) == "removed"
    assert classify_change(pkg("dev-main", "abc"), pkg("dev-main", "def")) == "unclassified"
    assert classify_change(pkg("dev-main"), pkg("1.0.0")) == "unclassified"


def test_change_allowed_matrix():
    assert change_allowed("patch", "patch")
    assert not change_allowed("minor", "patch")
    assert not change_allowed("major", "patch")
    assert change_allowed("minor", "minor")
    assert not change_allowed("major", "minor")
    assert change_allowed("major", "major")
    assert not change_allowed("added", "patch") and change_allowed("added", "minor")
    assert not change_allowed("removed", "patch") and change_allowed("removed", "minor")
    assert not change_allowed("unclassified", "minor") and change_allowed("unclassified", "major")
    assert not change_allowed("minor", "bogus"), "unknown limits fall back to patch"


def test_lock_violations_splits_excluded_and_bump_problems():
    before = {"a/a": pkg("1.0.0"), "b/b": pkg("1.0.0"), "c/c": pkg("1.0.0")}
    after = {"a/a": pkg("1.0.1"), "b/b": pkg("1.1.0"), "c/c": pkg("2.0.0")}
    excluded, violations = lock_violations(before, after, max_bump="patch", exclude_patterns=["c/*"])
    assert excluded == ["c/c 1.0.0 -> 2.0.0"]
    assert violations == ["b/b 1.0.0 -> 1.1.0 (minor)"]
    assert lock_violations(before, after, max_bump="major") == ([], [])


def test_unreadable_lock_is_a_violation():
    assert lock_violations({}, None, max_bump="major")[1]
    assert lock_violations(None, {}, max_bump="major")[1]


def test_load_locked_packages(tmp_path):
    lock = tmp_path / "composer.lock"
    assert load_locked_packages(lock) == {}
    lock.write_text(json.dumps({
        "packages": [{"name": "Vendor/Prod", "version": "1.0.0", "source": {"reference": "abc"}}],
        "packages-dev": [{"name": "vendor/dev", "version": "2.0.0", "dist": {"reference": "def"}}],
    }))
    assert load_locked_packages(lock) == {
        "vendor/prod": pkg("1.0.0", "abc"),
        "vendor/dev": pkg("2.0.0", "def", dev=True),
    }
    assert dev_only_packages(lock) == ["vendor/dev"]
    lock.write_text("{not json")
    assert load_locked_packages(lock) is None


# --- malformed-lock audit guard ------------------------------------------------------
from lock_policy import read_locked_packages  # noqa: E402

VALID_ENTRY = {"name": "vendor/app", "version": "1.0.0"}


def test_read_locked_packages_accepts_valid_minimal_locks(tmp_path):
    lock = tmp_path / "composer.lock"
    assert read_locked_packages(lock) == ({}, ""), "a missing lockfile is empty, not malformed"
    for data in (
        {"packages": []},
        {"packages": [], "packages-dev": []},
        {"packages": [{**VALID_ENTRY, "source": None, "dist": {"reference": None}}]},
    ):
        lock.write_text(json.dumps(data))
        packages, problem = read_locked_packages(lock)
        assert packages is not None and problem == "", data
    lock.write_text(json.dumps({"packages": [], "packages-dev": [{"name": "vendor/dev", "version": "2.0.0"}]}))
    assert read_locked_packages(lock)[0] == {"vendor/dev": pkg("2.0.0", dev=True)}


def test_read_locked_packages_rejects_structures_it_cannot_inspect(tmp_path):
    lock = tmp_path / "composer.lock"
    cases = [
        ("{not json", "cannot be read as JSON"),
        ("[]", "not a JSON object"),
        ("{}", "'packages' is missing or not a list"),
        ('{"packages": {}}', "'packages' is missing or not a list"),
        ('{"packages": null}', "'packages' is missing or not a list"),
        ('{"packages": 0}', "'packages' is missing or not a list"),
        ('{"packages": [], "packages-dev": {}}', "'packages-dev' is missing or not a list"),
        ('{"packages": [], "packages-dev": null}', "'packages-dev' is missing or not a list"),
        ('{"packages": [{}]}', "missing or empty 'name'"),
        ('{"packages": ["vendor/app"]}', "not an object"),
        ('{"packages": [{"name": "", "version": "1.0.0"}]}', "missing or empty 'name'"),
        ('{"packages": [{"name": ["x"], "version": "1.0.0"}]}', "missing or empty 'name'"),
        ('{"packages": [{"name": "vendor/app"}]}', "non-string 'version'"),
        ('{"packages": [{"name": "vendor/app", "version": " "}]}', "non-string 'version'"),
        ('{"packages": [{"name": "vendor/app", "version": 1}]}', "non-string 'version'"),
        ('{"packages": [{"name": "vendor/app", "version": "1.0.0", "dist": []}]}', "invalid 'dist'"),
        ('{"packages": [{"name": "vendor/app", "version": "1.0.0", "source": {"reference": 5}}]}', "invalid 'source'"),
        ('{"packages": [], "packages-dev": [{"name": "vendor/dev"}]}', "'packages-dev'"),
        (json.dumps({"packages": [VALID_ENTRY], "packages-dev": [{**VALID_ENTRY, "name": "Vendor/App"}]}),
         "listed more than once"),
    ]
    for raw, message in cases:
        lock.write_text(raw)
        packages, problem = read_locked_packages(lock)
        assert packages is None, raw
        assert message in problem, (raw, problem)
        assert load_locked_packages(lock) is None, raw
