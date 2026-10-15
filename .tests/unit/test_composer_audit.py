import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from composer_audit import parse_audit


def test_parse_audit_handles_list_entries():
    payload = {
        "advisories": {
            "pkg/list": [
                {
                    "advisoryId": "GHSA-1234",
                    "severity": "high",
                    "title": "Example advisory",
                    "patchedVersions": ">=1.2.3",
                    "cve": "CVE-2025-1234",
                    "link": "https://example.com/advisory",
                    "reportedAt": "2025-01-01T00:00:00Z",
                }
            ]
        }
    }

    result = parse_audit(json.dumps(payload))

    expected_entry = {
        "advisory_id": "GHSA-1234",
        "cve": "CVE-2025-1234",
        "advisory_url": "https://example.com/advisory",
        "reported_at": "2025-01-01T00:00:00Z",
        "severity": "high",
        "drupal_risk": "",
        "title": "Example advisory",
        "recommended": ">=1.2.3",
        "affected_versions": "",
        "patched_versions": ">=1.2.3",
    }
    assert result == {"pkg/list": {**expected_entry, "advisories": [expected_entry]}}


def test_parse_audit_handles_dict_entries():
    payload = {
        "advisories": {
            "pkg/dict": {
                "3": {
                    "advisoryId": "SA-CONTRIB-2025-099",
                    "title": "Drupal core - Moderately critical - Info disclosure",
                    "affectedVersions": "<2.0.10",
                    "severity": None,
                    "references": [
                        {"url": "https://example.org/security/SA-CONTRIB-2025-099"}
                    ],
                }
            }
        }
    }

    result = parse_audit(json.dumps(payload))

    expected_entry = {
        "advisory_id": "SA-CONTRIB-2025-099",
        "cve": "",
        "advisory_url": "https://example.org/security/SA-CONTRIB-2025-099",
        "reported_at": "",
        "severity": "unknown",
        "drupal_risk": "moderately critical",
        "title": "Drupal core - Moderately critical - Info disclosure",
        "recommended": "<2.0.10",
        "affected_versions": "<2.0.10",
        "patched_versions": "",
    }
    assert result == {"pkg/dict": {**expected_entry, "advisories": [expected_entry]}}


def test_parse_audit_ignores_unexpected_structures():
    payload = {
        "advisories": {
            "pkg/invalid": "unexpected",
            "pkg/empty": [],
        }
    }

    result = parse_audit(json.dumps(payload))

    assert result == {}


def test_parse_audit_keeps_every_advisory_and_acts_on_highest_severity():
    payload = {
        "advisories": {
            "vendor/multi": [
                {
                    "advisoryId": "GHSA-low",
                    "severity": "low",
                    "title": "Low issue",
                    "affectedVersions": "<1.0.5",
                    "cve": "CVE-2026-0001",
                },
                {
                    "advisoryId": "GHSA-crit",
                    "severity": "critical",
                    "title": "Critical issue",
                    "affectedVersions": ">=1.0.0,<1.0.7",
                    "cve": "CVE-2026-0002",
                },
                {
                    "advisoryId": "GHSA-none",
                    "severity": None,
                    "title": "Unrated issue",
                    "affectedVersions": "<1.0.3",
                },
                {
                    "advisoryId": "GHSA-crit",
                    "severity": "critical",
                    "title": "Duplicate entry",
                },
            ]
        }
    }

    result = parse_audit(json.dumps(payload))

    entry = result["vendor/multi"]
    # Top-level fields describe the highest-severity advisory.
    assert entry["advisory_id"] == "GHSA-crit"
    assert entry["severity"] == "critical"
    assert entry["cve"] == "CVE-2026-0002"
    # Every distinct advisory is retained, ordered by severity.
    assert [item["advisory_id"] for item in entry["advisories"]] == [
        "GHSA-crit",
        "GHSA-low",
        "GHSA-none",
    ]
    assert [item["severity"] for item in entry["advisories"]] == ["critical", "low", "unknown"]
    assert entry["advisories"][1]["cve"] == "CVE-2026-0001"
    assert entry["advisories"][0]["affected_versions"] == ">=1.0.0,<1.0.7"


def test_parse_audit_multi_advisory_dict_entries_preserve_order_for_equal_severity():
    payload = {
        "advisories": {
            "vendor/dict": {
                "0": {"advisoryId": "A-1", "severity": "medium"},
                "1": {"advisoryId": "A-2", "severity": "moderate"},
                "2": {"advisoryId": "A-3", "severity": "high"},
            }
        }
    }

    entry = parse_audit(json.dumps(payload))["vendor/dict"]

    assert entry["advisory_id"] == "A-3"
    assert [item["advisory_id"] for item in entry["advisories"]] == ["A-3", "A-1", "A-2"]
