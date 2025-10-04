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

    assert result == {
        "pkg/list": {
            "advisory_id": "GHSA-1234",
            "cve": "CVE-2025-1234",
            "advisory_url": "https://example.com/advisory",
            "reported_at": "2025-01-01T00:00:00Z",
            "severity": "high",
            "drupal_risk": "",
            "title": "Example advisory",
            "recommended": ">=1.2.3",
        }
    }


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

    assert result == {
        "pkg/dict": {
            "advisory_id": "SA-CONTRIB-2025-099",
            "cve": "",
            "advisory_url": "https://example.org/security/SA-CONTRIB-2025-099",
            "reported_at": "",
            "severity": "unknown",
            "drupal_risk": "moderately critical",
            "title": "Drupal core - Moderately critical - Info disclosure",
            "recommended": "<2.0.10",
        }
    }


def test_parse_audit_ignores_unexpected_structures():
    payload = {
        "advisories": {
            "pkg/invalid": "unexpected",
            "pkg/empty": [],
        }
    }

    result = parse_audit(json.dumps(payload))

    assert result == {}
