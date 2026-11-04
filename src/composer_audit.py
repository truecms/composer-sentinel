from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List

AdvisoryMap = Dict[str, Dict[str, Any]]

_DRUPAL_RISK_PATTERN = re.compile(
    r"\b(highly critical|moderately critical|less critical|not critical|critical)\b",
    re.IGNORECASE,
)
_SEVERITY_MAP = {
    'critical': 'critical',
    'high': 'high',
    'medium': 'medium',
    'moderate': 'medium',
    'low': 'low',
}


def _iter_entries(entries: object) -> Iterator[Dict[str, object]]:
    if isinstance(entries, dict):
        for value in entries.values():
            if isinstance(value, dict):
                yield value
    elif isinstance(entries, list):
        for value in entries:
            if isinstance(value, dict):
                yield value


def _first_string(value: object) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            if isinstance(item, str):
                stripped = item.strip()
                if stripped:
                    return stripped
    return ''


def _coalesce(entry: Dict[str, object], *keys: str) -> str:
    for key in keys:
        value = entry.get(key) if isinstance(entry, dict) else None
        candidate = _first_string(value)
        if candidate:
            return candidate
    return ''


def _normalize_severity(raw: str) -> str:
    lowered = raw.strip().lower() if raw else ''
    return _SEVERITY_MAP.get(lowered, 'unknown') if lowered else 'unknown'


def _extract_cve(entry: Dict[str, object]) -> str:
    candidate = _coalesce(entry, 'cve', 'cveId')
    if candidate:
        return candidate

    values = entry.get('cves')
    candidate = _first_string(values)
    if candidate:
        return candidate

    identifiers = entry.get('identifiers')
    if isinstance(identifiers, (list, tuple, set)):
        for identifier in identifiers:
            if isinstance(identifier, dict) and str(identifier.get('type', '')).lower() == 'cve':
                candidate = _first_string(identifier.get('value'))
                if candidate:
                    return candidate
    return ''


def _extract_advisory_url(entry: Dict[str, object]) -> str:
    direct = _coalesce(entry, 'link', 'advisoryUrl', 'url')
    if direct and direct.lower().startswith('http'):
        return direct

    urls_value = entry.get('urls')
    candidate = _first_string(urls_value)
    if candidate and candidate.lower().startswith('http'):
        return candidate

    for key in ('references', 'sources'):
        values = entry.get(key)
        if isinstance(values, (list, tuple, set)):
            for item in values:
                if isinstance(item, dict):
                    candidate = _coalesce(item, 'url')
                else:
                    candidate = _first_string(item)
                if candidate and candidate.lower().startswith('http'):
                    return candidate

    return ''


def _derive_drupal_risk(title: str) -> str:
    if not title:
        return ''
    match = _DRUPAL_RISK_PATTERN.search(title)
    if match:
        return match.group(1).lower()
    return ''


_SEVERITY_RANK = {
    'critical': 4,
    'high': 3,
    'medium': 2,
    'low': 1,
    'unknown': 0,
}


def severity_rank(severity: object) -> int:
    """Return a sortable rank for a normalised severity (higher is worse)."""
    return _SEVERITY_RANK.get(str(severity or '').strip().lower(), 0)


def _parse_entry(entry: Dict[str, object]) -> Dict[str, str]:
    advisory_id = _coalesce(entry, 'advisoryId', 'cve', 'id') or 'unknown-advisory'
    severity = _normalize_severity(_coalesce(entry, 'severity'))
    title = _coalesce(entry, 'title', 'link')
    recommended = _coalesce(
        entry,
        'patchedVersions',
        'fixVersion',
        'resolvedIn',
        'affectedVersions',
    )
    reported_at = _coalesce(
        entry,
        'reportedAt',
        'publishedAt',
        'disclosureDate',
        'date',
    )
    return {
        'advisory_id': advisory_id,
        'cve': _extract_cve(entry),
        'advisory_url': _extract_advisory_url(entry),
        'reported_at': reported_at,
        'severity': severity,
        'drupal_risk': _derive_drupal_risk(title) if severity == 'unknown' else '',
        'title': title,
        'recommended': recommended,
        'affected_versions': _coalesce(entry, 'affectedVersions'),
        'patched_versions': _coalesce(entry, 'patchedVersions', 'fixVersion', 'resolvedIn'),
    }


def parse_audit(raw: str) -> AdvisoryMap:
    """Parse ``composer audit --format=json`` output.

    Returns a map keyed by package. The top-level fields of each value
    describe the highest-severity advisory for that package (the one the
    run acts on); ``advisories`` lists every advisory reported for the
    package, ordered by descending severity, so each can be reported.
    """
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

        parsed: List[Dict[str, str]] = []
        seen: set = set()
        for entry in _iter_entries(entries):
            item = _parse_entry(entry)
            key = item['advisory_id']
            if key != 'unknown-advisory' and key in seen:
                continue
            seen.add(key)
            parsed.append(item)
        if not parsed:
            continue

        # Stable sort keeps the audit order for equal severities.
        parsed.sort(key=lambda item: -severity_rank(item['severity']))
        primary: Dict[str, object] = dict(parsed[0])
        primary['advisories'] = parsed
        advisories[str(package)] = primary

    return advisories


@dataclass
class AuditResult:
    """Outcome of one ``composer audit --format=json`` invocation.

    ``ok`` is False whenever the output cannot be trusted (unexpected exit
    code, empty or malformed JSON, invalid structure); ``advisories`` is then
    empty and must not be read as "no advisories".
    """

    ok: bool
    advisories: AdvisoryMap = field(default_factory=dict)
    abandoned: Dict[str, str] = field(default_factory=dict)
    error: str = ''


# Composer audit exit codes are a bitmask: 1 = vulnerable, 2 = abandoned.
AUDIT_EXIT_VULNERABLE = 1
VALID_AUDIT_EXIT_CODES = frozenset({0, 1, 2, 3})


def _structure_error(data: object) -> str:
    if not isinstance(data, dict):
        return 'top-level JSON value is not an object'
    if 'advisories' not in data:
        return "missing 'advisories' key"
    blocks = data.get('advisories')
    # PHP encodes an empty map as [], so an empty list means "no advisories".
    if isinstance(blocks, list) and not blocks:
        return ''
    if not isinstance(blocks, dict):
        return "'advisories' is not an object"
    for package, entries in blocks.items():
        if not isinstance(entries, (list, dict)):
            return f"advisories for {package} are not a list"
        values = entries.values() if isinstance(entries, dict) else entries
        if any(not isinstance(entry, dict) for entry in values):
            return f"advisories for {package} contain a non-object entry"
    abandoned = data.get('abandoned')
    if abandoned is not None and not isinstance(abandoned, (dict, list)):
        return "'abandoned' is not an object"
    return ''


def evaluate_audit(returncode: int, stdout: str, stderr: str = '') -> AuditResult:
    """Interpret a ``composer audit --format=json`` run.

    Exit codes 0-3 are valid; anything else (including the timeout code 124
    and Composer transport errors) is a failure. The JSON must be an object
    with an ``advisories`` map. Exit code bit 1 must agree with the parsed
    findings: a vulnerable exit status without parseable advisories fails.
    """
    detail = (stderr or '').strip().splitlines()
    tail = f": {detail[-1][:200]}" if detail else ''
    if returncode not in VALID_AUDIT_EXIT_CODES:
        return AuditResult(ok=False, error=f"composer audit exited with {returncode}{tail}")
    raw = (stdout or '').strip()
    if not raw:
        return AuditResult(ok=False, error=f"composer audit produced no JSON output{tail}")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return AuditResult(ok=False, error=f"composer audit output is not valid JSON: {exc}")
    problem = _structure_error(data)
    if problem:
        return AuditResult(ok=False, error=f"composer audit output has an unexpected structure: {problem}")
    advisories = parse_audit(raw)
    if returncode & AUDIT_EXIT_VULNERABLE and not advisories:
        return AuditResult(
            ok=False,
            error=f"composer audit exited with {returncode} (vulnerable) but reported no advisories",
        )
    return AuditResult(ok=True, advisories=advisories, abandoned=parse_abandoned(raw))


def parse_abandoned(raw: str) -> Dict[str, str]:
    """Return ``{package: replacement}`` from the ``abandoned`` block of audit JSON.

    Replacement is an empty string when Composer suggests no package.
    """
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    block = data.get('abandoned') if isinstance(data, dict) else None
    if not isinstance(block, dict):
        return {}
    return {
        str(package): (replacement.strip() if isinstance(replacement, str) else '')
        for package, replacement in block.items()
        if isinstance(package, str) and package.strip()
    }
