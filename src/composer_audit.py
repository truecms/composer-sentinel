from __future__ import annotations

import json
from typing import Dict, Iterable

AdvisoryMap = Dict[str, Dict[str, str]]


def _iter_entries(entries: object) -> Iterable[Dict[str, object]]:
    if isinstance(entries, dict):
        for value in entries.values():
            if isinstance(value, dict):
                yield value
    elif isinstance(entries, list):
        for value in entries:
            if isinstance(value, dict):
                yield value


def _coalesce(entry: Dict[str, object], *keys: str) -> str:
    for key in keys:
        value = entry.get(key) if isinstance(entry, dict) else None
        if isinstance(value, str):
            stripped = value.strip()
            if stripped:
                return stripped
    return ''


def parse_audit(raw: str) -> AdvisoryMap:
    advisories: AdvisoryMap = {}
    if not raw:
        return advisories

    data = json.loads(raw)
    advisory_blocks = data.get('advisories')
    if not isinstance(advisory_blocks, dict):
        return advisories

    for package, entries in advisory_blocks.items():
        if not entries:
            continue

        entry = next(_iter_entries(entries), None)
        if not entry:
            continue

        advisory_id = _coalesce(entry, 'advisoryId', 'cve', 'id') or 'unknown-advisory'
        severity = _coalesce(entry, 'severity') or 'unknown'
        title = _coalesce(entry, 'title', 'link')
        recommended = _coalesce(
            entry,
            'patchedVersions',
            'fixVersion',
            'resolvedIn',
            'affectedVersions',
        )

        advisories[str(package)] = {
            'advisory_id': advisory_id,
            'severity': severity,
            'title': title,
            'recommended': recommended,
        }

    return advisories
