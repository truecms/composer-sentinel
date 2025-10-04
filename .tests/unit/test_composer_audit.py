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
                }
            ]
        }
    }

    result = parse_audit(json.dumps(payload))

    assert result == {
        "pkg/list": {
            "advisory_id": "GHSA-1234",
            "severity": "high",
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
                    "title": "Facets - Info disclosure",
                    "affectedVersions": "<2.0.10",
                    "severity": None,
                }
            }
        }
    }

    result = parse_audit(json.dumps(payload))

    assert result == {
        "pkg/dict": {
            "advisory_id": "SA-CONTRIB-2025-099",
            "severity": "unknown",
            "title": "Facets - Info disclosure",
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
