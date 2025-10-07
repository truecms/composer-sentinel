import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ai_patch_recovery.logging import (  # noqa: E402
    LOG_FILENAME,
    append_log_entry,
    load_log_entries,
    record_rate_limit_event,
    resolve_log_path,
)


@pytest.fixture(autouse=True)
def reset_log(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    log_path = resolve_log_path()
    if log_path.exists():
        log_path.unlink()
    yield
    if log_path.exists():
        log_path.unlink()


def read_log_lines():
    log_path = resolve_log_path()
    if not log_path.exists():
        return []
    return log_path.read_text().splitlines()


def test_resolve_log_path_uses_runner_temp(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    log_path = resolve_log_path()
    assert log_path == Path(tmp_path) / LOG_FILENAME
    assert log_path.parent == Path(tmp_path)


def test_append_log_entry_appends_json_lines():
    entry_a = {
        "session_id": str(uuid4()),
        "timestamp": "2025-10-07T12:00:00Z",
        "action": "search",
        "outcome": "success",
        "details": "Found updated patch",
        "sources": ["https://www.drupal.org/project/drupal/issues/123"],
        "file_changes": [],
    }
    entry_b = {
        "session_id": str(uuid4()),
        "timestamp": "2025-10-07T12:00:05Z",
        "action": "apply-change",
        "outcome": "success",
        "details": "Removed outdated patch",
        "sources": [],
        "file_changes": [
            {
                "path": "composer.json",
                "change_type": "modify",
                "description": "Removed outdated patch",
            }
        ],
    }

    append_log_entry(entry_a)
    append_log_entry(entry_b)

    lines = read_log_lines()
    assert len(lines) == 2
    assert json.loads(lines[0]) == entry_a
    assert json.loads(lines[1]) == entry_b

    loaded = load_log_entries()
    assert loaded == [entry_a, entry_b]


def test_load_log_entries_handles_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    log_path = resolve_log_path()
    if log_path.exists():
        log_path.unlink()

    assert load_log_entries() == []


def test_record_rate_limit_event_appends_standardised_entry():
    session_id = str(uuid4())

    record_rate_limit_event(
        session_id=session_id,
        retry_after_seconds=4,
        details="OpenAI 429 response",
    )

    entries = load_log_entries()
    assert len(entries) == 1
    entry = entries[0]

    assert entry["session_id"] == session_id
    assert entry["action"] == "rate-limit"
    assert entry["outcome"] == "warning"
    assert entry["error_code"] == "OPENAI_RATE_LIMIT"
    assert entry["retry_after_seconds"] == 4
    assert "OpenAI 429 response" in entry["details"]
    assert "timestamp" in entry


def test_append_log_entry_creates_parent_directories(monkeypatch, tmp_path):
    nested_dir = tmp_path / "runner" / "temp"
    monkeypatch.setenv("RUNNER_TEMP", str(nested_dir))

    entry = {
        "session_id": str(uuid4()),
        "timestamp": "2025-10-07T12:00:10Z",
        "action": "summary",
        "outcome": "success",
        "details": "Wrote GitHub summary",
        "sources": [],
        "file_changes": [],
    }

    append_log_entry(entry)

    log_path = resolve_log_path()
    assert log_path.exists()
    with log_path.open() as handle:
        lines = handle.read().strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == entry
