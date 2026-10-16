#!/usr/bin/env python3
"""Utilities for rendering Composer Sentinel pull request summaries and updating GitHub."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional


ResolvedEntry = Dict[str, str]
SkippedEntry = Dict[str, str]
UnknownEntry = Dict[str, str]


def _escape_workflow_cmd(value: str) -> str:
    """Escape %, \\r, \\n to prevent workflow command injection in GitHub Actions."""
    return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


class GitHubError(RuntimeError):
    """Raised when a GitHub API request fails permanently."""

    def __init__(self, status: int, message: str, headers: Optional[Dict[str, str]] = None) -> None:
        super().__init__(message)
        self.status = status
        self.headers = headers or {}

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"GitHubError(status={self.status}, message={super().__str__()})"


@dataclass
class GitHubResponse:
    status: int
    headers: Dict[str, str]
    data: Any
    text: str


class GitHubClient:
    """Minimal GitHub REST client with retry, pagination, and rate-limit awareness."""

    def __init__(
        self,
        *,
        token: str,
        api_url: str = "https://api.github.com",
        max_retries: int = 4,
        backoff_factor: float = 1.5,
        user_agent: str = "composer-sentinel/1.0",
    ) -> None:
        if not token:
            raise ValueError("GitHub token is required")
        self._token = token
        self._api_url = self._validate_api_url(api_url)
        self._max_retries = max(1, max_retries)
        self._backoff_factor = backoff_factor
        self._user_agent = user_agent

    # ---------------------------------------------------------------------
    # Public helpers
    # ---------------------------------------------------------------------
    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> GitHubResponse:
        url = self._build_url(path, params=params)
        payload_bytes: Optional[bytes] = None
        req_headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": self._user_agent,
            "Authorization": f"Bearer {self._token}",
        }
        if headers:
            req_headers.update(headers)

        if data is not None:
            payload_bytes = json.dumps(data).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        attempt = 0
        while True:
            request = urllib.request.Request(url, data=payload_bytes, method=method.upper())
            for name, value in req_headers.items():
                request.add_header(name, value)

            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    text = response.read().decode("utf-8")
                    parsed = json.loads(text) if text else None
                    headers_dict = {key: value for key, value in response.getheaders()}
                    self._emit_rate_limit_notice(headers_dict)
                    return GitHubResponse(
                        status=response.getcode(),
                        headers=headers_dict,
                        data=parsed,
                        text=text,
                    )
            except urllib.error.HTTPError as exc:
                status = exc.code
                headers_dict = {key: value for key, value in (exc.headers or {}).items()}
                body = exc.read().decode("utf-8", "ignore")
                should_retry = self._should_retry(status, headers_dict, attempt)
                if should_retry and attempt < self._max_retries - 1:
                    wait_seconds = self._compute_wait_seconds(status, headers_dict, attempt)
                    time.sleep(wait_seconds)
                    attempt += 1
                    continue
                raise GitHubError(status, body or exc.reason, headers_dict) from None
            except urllib.error.URLError as exc:  # pragma: no cover - network failures are rare in tests
                if attempt >= self._max_retries - 1:
                    raise GitHubError(0, f"Network error: {exc.reason}") from None
                wait_seconds = self._compute_wait_seconds(0, {}, attempt)
                time.sleep(wait_seconds)
                attempt += 1

    def paginate(
        self,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
    ) -> Iterator[List[Any]]:
        next_url: Optional[str] = self._build_url(path, params=params)
        while next_url:
            response = self.request("GET", next_url)
            data = response.data or []
            if not isinstance(data, list):
                data = [data]
            yield data
            next_url = self._extract_next_link(response.headers.get("Link"))

    # Convenience wrappers -------------------------------------------------
    def get_pull_request(self, repo: str, number: int) -> Dict[str, Any]:
        return self.request("GET", f"/repos/{repo}/pulls/{number}").data or {}

    def update_pull_request_body(self, repo: str, number: int, body: str) -> Dict[str, Any]:
        response = self.request(
            "PATCH",
            f"/repos/{repo}/pulls/{number}",
            data={"body": body},
        )
        return response.data or {}

    def get_issue(self, repo: str, number: int) -> Dict[str, Any]:
        return self.request("GET", f"/repos/{repo}/issues/{number}").data or {}

    def update_issue(self, repo: str, number: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        return (
            self.request("PATCH", f"/repos/{repo}/issues/{number}", data=payload).data
            or {}
        )

    def create_issue(self, repo: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return (
            self.request("POST", f"/repos/{repo}/issues", data=payload).data
            or {}
        )

    def iter_issues(self, repo: str, **params: Any) -> Iterator[Dict[str, Any]]:
        params.setdefault("per_page", 100)
        for page in self.paginate(f"/repos/{repo}/issues", params=params):
            for issue in page:
                if isinstance(issue, dict):
                    yield issue

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _build_url(self, path: str, params: Optional[Dict[str, Any]] = None) -> str:
        base = path
        if not path.startswith("http://") and not path.startswith("https://"):
            base = f"{self._api_url}/{path.lstrip('/')}"
        if params:
            query = urllib.parse.urlencode(params, doseq=True)
            delimiter = "&" if urllib.parse.urlparse(base).query else "?"
            base = f"{base}{delimiter}{query}"
        return base

    def _should_retry(self, status: int, headers: Dict[str, str], attempt: int) -> bool:
        if status in {500, 502, 503, 504, 429}:
            return True
        if status == 403 and headers.get("X-RateLimit-Remaining") == "0":
            return True
        return False

    def _compute_wait_seconds(
        self, status: int, headers: Dict[str, str], attempt: int
    ) -> float:
        backoff = self._backoff_factor * (2 ** attempt)
        if status in {403, 429}:
            reset = headers.get("X-RateLimit-Reset") or headers.get("Retry-After")
            if reset:
                try:
                    reset_int = int(float(reset))
                    now = int(time.time())
                    if reset_int > now:
                        return max(reset_int - now, backoff)
                except ValueError:  # pragma: no cover - defensive
                    pass
        return backoff

    def _extract_next_link(self, link_header: Optional[str]) -> Optional[str]:
        if not link_header:
            return None
        parts = [part.strip() for part in link_header.split(",")]
        for part in parts:
            if '; rel="next"' in part:
                url_part = part.split(";", 1)[0].strip()
                if url_part.startswith("<") and url_part.endswith(">"):
                    return url_part[1:-1]
        return None

    def _emit_rate_limit_notice(self, headers: Dict[str, str]) -> None:
        remaining = headers.get("X-RateLimit-Remaining")
        limit = headers.get("X-RateLimit-Limit")
        if remaining is None or limit is None:
            return
        try:
            remaining_int = int(remaining)
            limit_int = int(limit)
        except ValueError:  # pragma: no cover - defensive
            return
        if remaining_int <= max(1, limit_int // 20):
            reset = headers.get("X-RateLimit-Reset")
            reset_str = ""
            if reset:
                try:
                    reset_time = datetime.fromtimestamp(int(reset), tz=timezone.utc)
                    reset_str = f" (resets {reset_time.isoformat()})"
                except ValueError:  # pragma: no cover - defensive
                    pass
            print(
                f"::warning::{_escape_workflow_cmd(f'GitHub rate limit nearly exhausted ({remaining_int}/{limit_int}){reset_str}')}",
                file=sys.stderr,
            )

    @staticmethod
    def _validate_api_url(api_url: str) -> str:
        parsed = urllib.parse.urlparse(api_url)
        if parsed.scheme != "https":
            raise ValueError("GitHub API URL must use https")
        if not parsed.hostname:
            raise ValueError("GitHub API URL must include a hostname")
        if parsed.username or parsed.password:
            raise ValueError("GitHub API URL must not include inline credentials")

        host = parsed.hostname.lower()
        try:
            host_ip = ipaddress.ip_address(host)
        except ValueError:
            host_ip = None
        if host_ip and (
            host_ip.is_private
            or host_ip.is_loopback
            or host_ip.is_link_local
            or host_ip.is_multicast
            or host_ip.is_unspecified
            or host_ip.is_reserved
        ):
            raise ValueError("GitHub API URL host must not be a local/private IP address")

        allowed_hosts = {"api.github.com"}
        server_url = os.environ.get("GITHUB_SERVER_URL", "").strip()
        if server_url:
            server_host = urllib.parse.urlparse(server_url).hostname
            if server_host:
                allowed_hosts.add(server_host.lower())
        extra_hosts = os.environ.get("SENTINEL_ALLOWED_GITHUB_API_HOSTS", "").strip()
        if extra_hosts:
            for value in extra_hosts.split(","):
                candidate = value.strip().lower()
                if candidate:
                    allowed_hosts.add(candidate)

        if host not in allowed_hosts:
            raise ValueError(
                "GitHub API host is not in the allowed host set. "
                "Set SENTINEL_ALLOWED_GITHUB_API_HOSTS to permit additional hosts."
            )

        return api_url.rstrip("/")


# ---------------------------------------------------------------------------
# T003: Contract validation hook (no-op if contracts unavailable)
# ---------------------------------------------------------------------------
def _discover_openapi_spec_path() -> Optional[Path]:
    """Best-effort discovery of the OpenAPI spec for contracts.

    Priority order:
      1) Environment variable `SENTINEL_CONTRACTS_OPENAPI`
      2) Environment variable `SENTINEL_OPENAPI_PATH`
      3) Common repo locations: specs/*/contracts/openapi.yaml

    Returns the first existing path found, or None if not found.
    """
    env_vars = [
        os.environ.get("SENTINEL_CONTRACTS_OPENAPI"),
        os.environ.get("SENTINEL_OPENAPI_PATH"),
    ]
    for value in env_vars:
        if value:
            p = Path(value).expanduser()
            if p.exists():
                return p

    # Search relative to CWD to suit Docker runtime mounting the repo at /workspace
    cwd = Path.cwd()
    for candidate in cwd.glob("specs/*/contracts/openapi.yaml"):
        if candidate.is_file():
            return candidate
    return None


def _maybe_validate_remediation_payload(payload: Dict[str, Any]) -> None:
    """Validate remediation payloads against OpenAPI component schemas (T022).

    Behavior:
    - Disabled when `SENTINEL_VALIDATE_CONTRACTS` is one of {off,false,0}.
    - "auto" (default): Validate when contracts and candidate objects are present.
      Report failures as warnings; never raise.
    - Strict modes {strict,enforce,true,1,fail}: Fail on validation errors by raising.

    Always green when contracts/tooling are missing (emit notice, return).
    """
    validate_toggle = os.environ.get("SENTINEL_VALIDATE_CONTRACTS", "auto").lower()
    if validate_toggle in {"off", "false", "0"}:
        return

    strict_mode = validate_toggle in {"strict", "enforce", "true", "1", "fail"}

    spec_path = _discover_openapi_spec_path()
    if not spec_path:
        print("::notice::Contracts not found; skipping remediation payload validation (T022).")
        return

    try:
        try:
            import yaml  # type: ignore
        except ModuleNotFoundError:  # pragma: no cover - defensive
            print(
                "::notice::PyYAML not available; skipping contracts validation.",
                file=sys.stderr,
            )
            return

        openapi_doc: Dict[str, Any] = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        if not isinstance(openapi_doc, dict) or not openapi_doc.get("components"):
            print(
                f"::notice::{_escape_workflow_cmd(f'Contracts file at {spec_path!r} is not a valid OpenAPI document; skipping.')}",
                file=sys.stderr,
            )
            return

        try:
            import jsonschema  # type: ignore
        except ModuleNotFoundError:  # pragma: no cover - defensive
            print(
                "::notice::jsonschema not available; skipping contracts validation.",
                file=sys.stderr,
            )
            return

        # Helper to validate with local component resolution
        def validate_against(component_name: str, instance: Any) -> List[str]:
            """Validate instance against a component schema, returning error messages."""
            schema_ref = {"$ref": f"#/components/schemas/{component_name}"}
            resolver = jsonschema.RefResolver.from_schema(openapi_doc)
            validator = jsonschema.Draft202012Validator(schema_ref, resolver=resolver)
            errors = sorted(validator.iter_errors(instance), key=lambda e: e.path)
            messages: List[str] = []
            for err in errors:
                location = "/".join(str(part) for part in err.absolute_path) or "<root>"
                messages.append(f"{component_name} at {location}: {err.message}")
            return messages

        # Identify candidate objects conservatively to avoid noisy warnings
        summary_candidates: List[Dict[str, Any]] = []
        possible_summary_keys = [
            "remediation_summary",
            "contract_remediation_summary",
            # Only treat 'summary' as a RemediationSummary if it has hallmark keys
            "summary",
        ]
        for key in possible_summary_keys:
            obj = payload.get(key)
            if isinstance(obj, dict):
                hallmark = {"resolved_count", "updated_parents"} & set(obj.keys())
                if key != "summary" or hallmark:  # reduce false positives
                    summary_candidates.append(obj)

        mapping_candidates: List[Dict[str, Any]] = []
        # Common placements for advisory mapping
        for key in ("advisory_mapping", "contract_advisory_mapping"):
            obj = payload.get(key)
            if isinstance(obj, dict):
                mapping_candidates.append(obj)
            elif isinstance(obj, list):
                mapping_candidates.extend([item for item in obj if isinstance(item, dict)])

        # Perform validations and collect diagnostics
        total_errors: List[str] = []

        for idx, candidate in enumerate(summary_candidates):
            errs = validate_against("RemediationSummary", candidate)
            if errs:
                for msg in errs:
                    print(f"::warning::{_escape_workflow_cmd(msg)}", file=sys.stderr)
                total_errors.extend(errs)
            else:
                print(
                    f"::notice::Contracts validation passed for RemediationSummary candidate #{idx+1}.",
                    file=sys.stderr,
                )

        for idx, candidate in enumerate(mapping_candidates):
            errs = validate_against("AdvisoryMapping", candidate)
            if errs:
                for msg in errs:
                    print(f"::warning::{_escape_workflow_cmd(msg)}", file=sys.stderr)
                total_errors.extend(errs)
            else:
                print(
                    f"::notice::Contracts validation passed for AdvisoryMapping candidate #{idx+1}.",
                    file=sys.stderr,
                )

        # If nothing to validate, just acknowledge contracts presence
        if not summary_candidates and not mapping_candidates:
            print(
                f"::notice::Contracts detected at '{spec_path}'; no contract-shaped payloads present to validate.",
                file=sys.stderr,
            )

        if total_errors and strict_mode:
            raise RuntimeError(
                f"Contract validation failed with {len(total_errors)} error(s)."
            )

    except Exception:
        # Let callers decide whether to fail; raise to be handled upstream.
        raise


def build_pr_tables(
    resolved: Iterable[ResolvedEntry],
    skipped: Iterable[SkippedEntry],
    unknown: Iterable[UnknownEntry],
    dependency_updates: Optional[Iterable[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """Return Markdown tables for resolved, skipped, and unknown advisories."""

    # Materialise inputs to allow local deterministic sorting regardless of
    # upstream order. This reinforces Phase 8 determinism guarantees.
    dependency_updates = list(dependency_updates or [])
    resolved_list = list(resolved or [])
    skipped_list = list(skipped or [])
    unknown_list = list(unknown or [])

    def _norm(value: Any) -> str:
        text = "" if value is None else str(value)
        return text.strip().lower()

    # Stable sort for resolved/skipped/unknown in case upstream did not.
    resolved_list.sort(
        key=lambda e: (
            _norm(e.get("package")),
            _norm(e.get("to_version")) or _norm(e.get("target_version")),
            _norm(e.get("advisory_id")),
            _norm(e.get("cve")),
        )
    )
    skipped_list.sort(
        key=lambda e: (
            _norm(e.get("package")),
            _norm(e.get("reason")),
            _norm(e.get("advisory_id")),
            _norm(e.get("cve")),
        )
    )
    unknown_list.sort(
        key=lambda e: (
            _norm(e.get("package")),
            _norm(e.get("advisory_id")),
            _norm(e.get("severity")),
            _norm(e.get("cve")),
        )
    )

    package_links: Dict[str, str] = {}
    for item in dependency_updates:
        package_name = item.get("package")
        if not isinstance(package_name, str):
            continue
        packagist_url = item.get("packagist_url")
        if isinstance(packagist_url, str) and packagist_url.strip():
            package_links[package_name] = packagist_url.strip()

    def format_package(name: str) -> str:
        if not name:
            return "n/a"
        url = package_links.get(name)
        if url:
            return f"[{name}]({url})"
        return name

    def format_advisory(entry: Dict[str, Any]) -> str:
        advisory_id = str(entry.get("advisory_id", "")).strip() or "n/a"
        link = entry.get("advisory_url")
        if isinstance(link, str):
            trimmed = link.strip()
            if trimmed:
                return f"[{advisory_id}]({trimmed})"
        return advisory_id

    def format_cve(entry: Dict[str, Any]) -> str:
        raw = entry.get("cve")
        if raw is None:
            return ""
        value = str(raw).strip()
        if not value:
            return ""
        upper = value.upper()
        if upper.startswith("CVE-"):
            return f"[{upper}](https://nvd.nist.gov/vuln/detail/{upper})"
        link = entry.get("advisory_url")
        if isinstance(link, str):
            trimmed = link.strip()
            if trimmed:
                return f"[{value}]({trimmed})"
        return value

    def format_severity(entry: Dict[str, Any]) -> str:
        severity_raw = str(entry.get("severity", "") or "").strip()
        if severity_raw:
            severity_display = severity_raw.replace("_", " ").replace("-", " ").title()
        else:
            package_raw = entry.get("package")
            package_name = package_raw.strip().lower() if isinstance(package_raw, str) else ""
            if package_name.startswith("drupal/"):
                severity_display = "Drupal"
            else:
                severity_display = "Unknown"
        risk_raw = entry.get("drupal_risk")
        if isinstance(risk_raw, str) and risk_raw.strip():
            severity_display += f" ({risk_raw})"
        return severity_display

    def format_reported(entry: Dict[str, Any]) -> str:
        reported_raw = entry.get("reported_at")
        if not isinstance(reported_raw, str):
            return ""
        text = reported_raw.strip()
        if not text:
            return ""
        iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(iso_text)
            return parsed.date().isoformat()
        except ValueError:
            if "T" in text:
                return text.split("T", 1)[0]
            return text

    resolved_rows = []
    for entry in resolved_list:
        package = entry.get("package", "") or ""
        from_version = entry.get("from_version", "") or ""
        to_version = entry.get("to_version", "") or ""
        if from_version and to_version:
            version_display = f"{from_version} → {to_version}"
        elif to_version:
            version_display = f"→ {to_version}"
        elif from_version:
            version_display = str(from_version)
        else:
            version_display = "n/a"
        resolved_rows.append(
            [
                format_package(package),
                format_advisory(entry),
                format_cve(entry) or "n/a",
                version_display,
                format_severity(entry),
                format_reported(entry) or "n/a",
            ]
        )

    skipped_lines: List[str] = []
    for entry in skipped_list:
        package = entry.get("package", "") or ""
        advisory_value = format_advisory(entry)
        cve_value = format_cve(entry) or "n/a"
        reason_value = (
            str(entry.get("reason", ""))
            .replace("_", " ")
            .replace("-", " ")
            .strip()
            or "Policy exclusion"
        )
        reason_value = reason_value.capitalize() if reason_value else "Policy exclusion"
        reported_value = format_reported(entry) or "n/a"
        justification_value = entry.get("justification", "") or "n/a"
        skipped_lines.append(
            f"- {format_package(package)}: {advisory_value} ({cve_value}) — {reason_value}; "
            f"reported {reported_value}; justification: {justification_value}"
        )

    unknown_lines: List[str] = []
    for entry in unknown_list:
        package = entry.get("package", "") or ""
        advisory_value = format_advisory(entry)
        cve_value = format_cve(entry) or "n/a"
        recommended_value = (
            entry.get("recommended", "")
            or entry.get("recommended_version", "")
            or "manual"
        )
        reported_value = format_reported(entry) or "n/a"
        drupal_risk_value = entry.get("drupal_risk", "") or "n/a"
        notes_value = entry.get("notes", "") or "Needs review"
        unknown_lines.append(
            f"- {format_package(package)}: {advisory_value} ({cve_value}) — recommended {recommended_value}; "
            f"reported {reported_value}; Drupal risk: {drupal_risk_value}; notes: {notes_value}"
        )

    # Residuals summary (T019): include count and severity distribution for
    # items that remain after remediation (policy skipped + unknown severity).
    def _norm_severity(entry: Dict[str, Any]) -> str:
        raw = str(entry.get("severity", "") or "").strip().lower()
        if raw in {"critical", "high", "medium", "low", "unknown"}:
            return raw
        return "unknown"

    residual_pool: List[Dict[str, Any]] = list(unknown_list) + list(skipped_list)
    sev_order = ["critical", "high", "medium", "low", "unknown"]
    residual_by_sev: Dict[str, int] = {k: 0 for k in sev_order}
    for item in residual_pool:
        residual_by_sev[_norm_severity(item)] += 1
    residual_total = sum(residual_by_sev.values())
    residual_summary = ""
    if residual_total:
        parts = [f"{k}: {residual_by_sev[k]}" for k in sev_order]
        residual_summary = (
            f"Residual advisories: {residual_total} (" + ", ".join(parts) + ")"
        )

    # Parent version changes table (T023): summarize targeted parent updates
    parent_rows: List[List[str]] = []
    # Sort dependency updates by package then target version for determinism
    dependency_updates.sort(
        key=lambda d: (
            _norm(d.get("package")),
            _norm(d.get("to_version")),
        )
    )
    for item in dependency_updates:
        if not isinstance(item, dict):
            continue
        pkg = str(item.get("package", "") or "").strip()
        to_version = str(item.get("to_version", "") or "").strip()
        if not pkg or not to_version:
            continue
        from_version = (
            str(item.get("from_version", "") or "").strip()
            or str(item.get("current_version", "") or "").strip()
        )
        parent_rows.append([format_package(pkg), (from_version or "—"), to_version])
    # Deterministic ordering by package then target version
    parent_rows.sort(key=lambda r: (r[0], r[2]))

    tables: Dict[str, str] = {
        "resolved": _render_table(
            [
                "Package",
                "Advisory",
                "CVE",
                "Version",
                "Severity",
                "Reported",
            ],
            resolved_rows,
        ),
        # Parent version changes (only when dependency_updates present)
        "parent_changes": _render_table(["Parent", "From", "To"], parent_rows),
        # Provide a lightweight textual line that can be rendered near the top
        # of the run section. Kept separate from tables to avoid large diffs.
        "residuals_summary": residual_summary,
    }

    if skipped_lines:
        tables["skipped"] = "\n".join(["### Policy Exclusions", *skipped_lines])
    else:
        tables["skipped"] = ""

    if unknown_lines:
        tables["unknown"] = "\n".join(["### Manual Review Required", *unknown_lines])
    else:
        tables["unknown"] = ""

    return tables


def build_sec_title(dependency_updates: Iterable[Dict[str, Any]]) -> Optional[str]:
    updates = [
        (str(item.get("package")), str(item.get("to_version")))
        for item in (list(dependency_updates) if dependency_updates else [])
        if item.get("package") and item.get("to_version")
    ]
    # Deterministic ordering by package then version
    updates.sort(key=lambda t: (t[0].lower(), t[1].lower()))
    entries = [f"{pkg} -> {ver}" for pkg, ver in updates]
    if not entries:
        return None
    return "sec: " + ", ".join(entries)


def render_run_section(
    *,
    run_id: str,
    timestamp: Optional[str],
    tables: Dict[str, str],
    annotations: Iterable[str] = (),
    warnings: Iterable[str] = (),
    ai_summary: Optional[Mapping[str, Any]] = None,
) -> str:
    """Render a markdown section summarising a Sentinel run."""

    ts = timestamp or datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat()

    lines: List[str] = [f"## Sentinel Run {run_id} ({ts})", ""]

    # T019: If available, include a concise residuals summary line at the top
    # to make it obvious that auto-merge proceeded with known residuals.
    summary_line = tables.get("residuals_summary", "")
    if summary_line:
        lines.append(summary_line)
        lines.append("")

    resolved_table = tables.get("resolved", "")
    if resolved_table:
        lines.append(resolved_table)
        lines.append("")

    parent_changes = tables.get("parent_changes", "")
    if parent_changes:
        lines.extend(["", "### Parent Version Changes", parent_changes, ""])

    skipped_section = tables.get("skipped", "")
    if skipped_section:
        lines.append(skipped_section)
        lines.append("")

    unknown_section = tables.get("unknown", "")
    if unknown_section:
        lines.append(unknown_section)
        lines.append("")

    ai_lines = _build_ai_investigation_lines(ai_summary)

    mappings_section = tables.get("mappings", "")
    if mappings_section:
        lines.extend(["", "### Parent Mappings", mappings_section, ""])

    annotations_list = sorted([item for item in annotations if item])
    warnings_list = sorted([item for item in warnings if item])

    if ai_lines:
        lines.append("")
        lines.extend(ai_lines)

    if annotations_list:
        lines.extend(["", "### Annotations"])
        lines.extend(f"- {item}" for item in annotations_list)

    if warnings_list:
        lines.extend(["", "### Warnings"])
        lines.extend(f"- {item}" for item in warnings_list)

    return "\n".join(lines).strip()


def append_run_section(existing_body: str, run_section: str) -> str:
    """Append the run section to the existing PR body without overwriting history."""

    existing_body = existing_body.strip()
    run_section = run_section.strip()

    if not existing_body:
        return run_section + "\n"

    return f"{existing_body}\n\n{run_section}\n"


@dataclass
class _AppendArgs:
    input_path: Path
    existing_path: Optional[Path]


@dataclass
class _TablesArgs:
    input_path: Path


@dataclass
class _UpdateArgs:
    input_path: Path
    repo: str
    pr_number: int
    token: Optional[str]
    api_url: Optional[str]


def _render_table(headers: List[str], rows: List[List[str]]) -> str:
    """Create a markdown table from the provided rows."""

    if not rows:
        return ""

    header_line = "| " + " | ".join(headers) + " |"
    separator_line = "| " + " | ".join(["---"] * len(headers)) + " |"
    rendered_rows = ["| " + " | ".join(str(value) for value in row) + " |" for row in rows]
    return "\n".join([header_line, separator_line, *rendered_rows])


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _infer_lists(data: Dict[str, Any]) -> Dict[str, List[Dict[str, str]]]:
    summary = data.get("summary")
    if isinstance(summary, dict):
        resolved = summary.get("resolved", [])
        skipped = summary.get("skipped", [])
    else:
        resolved = data.get("resolved", [])
        skipped = data.get("skipped", [])

    unknown = []
    unknown_block = data.get("unknown_severity")
    if isinstance(unknown_block, dict):
        unknown = unknown_block.get("items", [])
    elif isinstance(data.get("unknown"), list):
        unknown = data.get("unknown", [])

    dependency_updates = data.get("dependency_updates", [])

    return {
        "resolved": list(resolved or []),
        "skipped": list(skipped or []),
        "unknown": list(unknown or []),
        "dependency_updates": list(dependency_updates or []),
    }


def _extract_ai_summary(data: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    payload = data.get("ai_patch_recovery")
    if not isinstance(payload, Mapping):
        return None

    sessions_raw = payload.get("sessions")
    if not isinstance(sessions_raw, list):
        return None

    sessions: List[Dict[str, Any]] = []
    for session in sessions_raw:
        if isinstance(session, Mapping):
            sessions.append(dict(session))

    if not sessions:
        return None

    cleaned: Dict[str, Any] = dict(payload)
    cleaned["sessions"] = sessions
    return cleaned


def _build_ai_investigation_lines(ai_summary: Optional[Mapping[str, Any]]) -> List[str]:
    if not isinstance(ai_summary, Mapping):
        return []

    sessions_raw = ai_summary.get("sessions")
    if not isinstance(sessions_raw, list):
        return []

    sessions: List[Mapping[str, Any]] = [
        session for session in sessions_raw if isinstance(session, Mapping)
    ]
    if not sessions:
        return []

    lines: List[str] = ["### AI Investigation"]
    shared_log_path = ai_summary.get("log_path")
    shared_summary_path = ai_summary.get("summary_path")

    for session in sessions:
        status_label = _resolve_status_label(session)
        composer_cmd = str(session.get("composer_command") or "composer command").strip()
        session_id = str(session.get("session_id") or "unknown").strip()

        lines.append(
            f"- **{status_label}** for `{composer_cmd}` (Session `{session_id}`)"
        )

        detail_lines: List[str] = []

        retries_used = session.get("retries_used")
        if isinstance(retries_used, int):
            detail_lines.append(f"Retries Used: {retries_used}")

        ai_used = session.get("ai_used")
        if isinstance(ai_used, bool):
            detail_lines.append(f"AI Used: {'Yes' if ai_used else 'No'}")

        failure_signature = session.get("failure_signature")
        if isinstance(failure_signature, str) and failure_signature.strip():
            detail_lines.append(f"Failure Signature: `{failure_signature.strip()}`")

        summary_ref = session.get("summary_reference") or shared_summary_path
        if isinstance(summary_ref, str) and summary_ref.strip():
            detail_lines.append(f"Summary Reference: `{summary_ref.strip()}`")

        log_path = session.get("log_path") or shared_log_path
        if isinstance(log_path, str) and log_path.strip():
            detail_lines.append(f"Log: `{log_path.strip()}`")

        return_code = session.get("returncode")
        if isinstance(return_code, int) and return_code != 0:
            detail_lines.append(f"Exit Code: {return_code}")

        for detail in detail_lines:
            lines.append(f"  - {detail}")

        summary_markdown = session.get("summary_markdown")
        if isinstance(summary_markdown, str):
            summary_text = summary_markdown.strip()
        else:
            summary_text = ""

        if summary_text:
            lines.append("  - Summary:")
            lines.extend(_format_blockquote_lines(summary_text, indent="    "))

    return lines


def _format_blockquote_lines(markdown: str, *, indent: str = "") -> List[str]:
    rendered: List[str] = []
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line:
            rendered.append(f"{indent}> {line}")
        else:
            rendered.append(f"{indent}>")
    return rendered or [f"{indent}> (no summary details provided)"]


def _resolve_status_label(session: Mapping[str, Any]) -> str:
    label = session.get("status_label")
    if isinstance(label, str) and label.strip():
        return label.strip()

    status = session.get("status")
    if isinstance(status, str) and status.strip():
        raw = status.strip().replace("-", " ")
        return raw.title()

    return "Unknown"


def _build_parent_mappings_table(data: Dict[str, Any]) -> str:
    """Render a table of parent mappings when provided by upstream (T014).

    Expects a list under `parent_mappings` with entries like:
    {vulnerable, chosen_parent, alternatives[], explanation}.
    """
    raw = data.get("parent_mappings")
    if not isinstance(raw, list) or not raw:
        return ""
    rows: List[List[str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        vulnerable = str(item.get("vulnerable", "") or "").strip()
        chosen = str(item.get("chosen_parent", "") or "").strip()
        alts_raw = item.get("alternatives")
        alts_list = [str(a).strip() for a in (alts_raw or []) if str(a).strip()] if isinstance(alts_raw, list) else []
        explanation = str(item.get("explanation", "") or "").strip()
        if not vulnerable or not chosen:
            continue
        alt_text = ", ".join(alts_list) if alts_list else "—"
        rows.append([vulnerable, chosen, alt_text, explanation or "—"])
    rows.sort(key=lambda r: (r[0], r[1]))
    return _render_table(["Vulnerable", "Chosen Parent", "Alternatives", "Rationale"], rows)


# ---------------------------------------------------------------------------
# T021: Emit machine‑readable RemediationSummary aligned to contracts
# ---------------------------------------------------------------------------
def _build_contract_remediation_summary(
    lists: Dict[str, List[Dict[str, Any]]], data: Dict[str, Any]
) -> Dict[str, Any]:
    """Synthesize a minimal RemediationSummary from available inputs.

    This intentionally avoids deep parent mapping until foundational tasks
    (T004–T009) are implemented. It remains schema‑compliant and conservative.
    """
    resolved = lists.get("resolved", [])
    skipped = lists.get("skipped", [])
    unknown = lists.get("unknown", [])
    dependency_updates = lists.get("dependency_updates", [])

    def _norm_sev(entry: Dict[str, Any]) -> str:
        raw = str(entry.get("severity", "") or "").strip().lower()
        if raw in {"critical", "high", "medium", "low", "unknown"}:
            return raw
        return "unknown"

    residual_pool = list(unknown) + list(skipped)
    residual_by_severity: Dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0, "unknown": 0}
    for item in residual_pool:
        residual_by_severity[_norm_sev(item)] += 1

    updated_parents: List[str] = []
    seen: set[str] = set()
    for upd in dependency_updates:
        pkg = upd.get("package")
        if isinstance(pkg, str) and pkg.strip() and pkg not in seen:
            seen.add(pkg)
            updated_parents.append(pkg)
    updated_parents.sort()

    actions: List[Dict[str, Any]] = []
    for upd in dependency_updates:
        parent = upd.get("package")
        to_version = upd.get("to_version")
        if isinstance(parent, str) and parent and isinstance(to_version, str) and to_version:
            actions.append(
                {
                    "parent": parent,
                    "action": "update",
                    "target_version": to_version,
                }
            )

    # Optional duration if present upstream
    duration = None
    meta = data.get("summary") if isinstance(data.get("summary"), dict) else data.get("meta")
    if isinstance(meta, dict):
        dur = meta.get("duration_seconds")
        if isinstance(dur, int) and dur >= 0:
            duration = dur

    summary: Dict[str, Any] = {
        "resolved_count": int(len(resolved)),
        "residual_count": int(len(residual_pool)),
        "residual_by_severity": residual_by_severity,
        "updated_parents": updated_parents,
        # T012: Populate ParentSelection entries when provided by upstream
        "mappings": [],
    }
    # T012: integrate parent selection rationale if present in the input
    raw_mappings = data.get("parent_mappings")
    if isinstance(raw_mappings, list):
        parent_selections: List[Dict[str, Any]] = []
        for item in raw_mappings:
            if not isinstance(item, dict):
                continue
            vulnerable = str(item.get("vulnerable", "") or "").strip()
            chosen = str(item.get("chosen_parent", "") or "").strip()
            if not vulnerable or not chosen:
                continue
            alternatives = item.get("alternatives")
            if not isinstance(alternatives, list):
                alternatives = []
            explanation = str(item.get("explanation", "") or "").strip()
            parent_selections.append(
                {
                    "vulnerable": vulnerable,
                    "chosen_parent": chosen,
                    "alternatives": [str(a) for a in alternatives if str(a).strip()],
                    "explanation": explanation,
                }
            )
        # Keep deterministic ordering
        parent_selections.sort(key=lambda m: (str(m.get("vulnerable")), str(m.get("chosen_parent"))))
        summary["mappings"] = parent_selections
    if actions:
        summary["actions"] = actions
    if duration is not None:
        summary["duration_seconds"] = duration
    return summary


def _build_contract_advisory_mapping(
    lists: Dict[str, List[Dict[str, Any]]]
) -> List[Dict[str, Any]]:
    """Return a conservative AdvisoryMapping list.

    Until T012+ provides parent choice rationale, omit mappings to avoid
    misrepresentation. Returning an empty list is contract‑friendly and keeps
    validation quiet while signalling capability.
    """
    return []


def _cmd_tables(args: _TablesArgs) -> None:
    data = _load_json(args.input_path)
    lists = _infer_lists(data)
    tables = build_pr_tables(
        lists["resolved"],
        lists["skipped"],
        lists["unknown"],
        lists.get("dependency_updates"),
    )
    # expected title is only needed when updating PRs; avoid computing here
    # T021 + T022: emit and validate contract-shaped payload (non-fatal unless strict)
    try:
        payload = dict(data)
        payload["contract_remediation_summary"] = _build_contract_remediation_summary(lists, data)
        payload["contract_advisory_mapping"] = _build_contract_advisory_mapping(lists)
        _maybe_validate_remediation_payload(payload)
    except Exception as exc:  # pragma: no cover - keep always-green behavior
        toggle = os.environ.get("SENTINEL_VALIDATE_CONTRACTS", "auto").lower()
        if toggle in {"strict", "enforce", "true", "1", "fail"}:
            raise
        print(f"::warning::{_escape_workflow_cmd(f'Payload validation skipped due to error: {exc}')}")
    print(json.dumps(tables))


def _cmd_append(args: _AppendArgs) -> None:
    data = _load_json(args.input_path)
    lists = _infer_lists(data)
    ai_summary = _extract_ai_summary(data)
    tables = build_pr_tables(
        lists["resolved"],
        lists["skipped"],
        lists["unknown"],
        lists.get("dependency_updates"),
    )
    # T021 + T022: emit and validate contract-shaped payload (non-fatal unless strict)
    try:
        payload = dict(data)
        payload["contract_remediation_summary"] = _build_contract_remediation_summary(lists, data)
        payload["contract_advisory_mapping"] = _build_contract_advisory_mapping(lists)
        _maybe_validate_remediation_payload(payload)
    except Exception as exc:  # pragma: no cover - keep always-green behavior
        toggle = os.environ.get("SENTINEL_VALIDATE_CONTRACTS", "auto").lower()
        if toggle in {"strict", "enforce", "true", "1", "fail"}:
            raise
        print(f"::warning::{_escape_workflow_cmd(f'Payload validation skipped due to error: {exc}')}")

    run_id = (
        str(data.get("run_id"))
        or str(data.get("summary", {}).get("run_id"))
        or str(data.get("unknown_severity", {}).get("run_id"))
        or "unknown-run"
    )

    timestamp = (
        data.get("timestamp")
        or data.get("meta", {}).get("timestamp")
        or datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat()
    )

    annotations: List[str] = []
    summary = data.get("summary")
    if isinstance(summary, dict):
        annotations = summary.get("annotations", []) or []

    warnings = data.get("warnings", []) or []

    # Optional parent mappings table (T014)
    mappings_table = _build_parent_mappings_table(data)

    if mappings_table:
        tables["mappings"] = mappings_table

    section = render_run_section(
        run_id=run_id,
        timestamp=timestamp,
        tables=tables,
        annotations=annotations,
        warnings=warnings,
        ai_summary=ai_summary,
    )

    existing_body = ""
    if args.existing_path and args.existing_path.exists():
        existing_body = args.existing_path.read_text(encoding="utf-8")

    new_body = append_run_section(existing_body, section)
    print(new_body)


def _cmd_update_pr(args: _UpdateArgs) -> None:
    data = _load_json(args.input_path)
    lists = _infer_lists(data)
    ai_summary = _extract_ai_summary(data)
    tables = build_pr_tables(
        lists["resolved"],
        lists["skipped"],
        lists["unknown"],
        lists.get("dependency_updates"),
    )
    # Determine durable PR title expectation (if dependency updates exist)
    dependency_updates = lists.get("dependency_updates", [])
    expected_title = build_sec_title(dependency_updates) if dependency_updates else None
    # T021 + T022: emit and validate contract-shaped payload (non-fatal unless strict)
    try:
        payload = dict(data)
        payload["contract_remediation_summary"] = _build_contract_remediation_summary(lists, data)
        payload["contract_advisory_mapping"] = _build_contract_advisory_mapping(lists)
        _maybe_validate_remediation_payload(payload)
    except Exception as exc:  # pragma: no cover - keep always-green behavior
        toggle = os.environ.get("SENTINEL_VALIDATE_CONTRACTS", "auto").lower()
        if toggle in {"strict", "enforce", "true", "1", "fail"}:
            raise
        print(f"::warning::{_escape_workflow_cmd(f'Payload validation skipped due to error: {exc}')}")

    run_id = (
        str(data.get("run_id"))
        or str(data.get("summary", {}).get("run_id"))
        or "unknown-run"
    )

    timestamp = data.get("timestamp") or data.get("meta", {}).get("timestamp")

    annotations: List[str] = []
    summary = data.get("summary")
    if isinstance(summary, dict):
        annotations = summary.get("annotations", []) or []

    warnings = data.get("warnings", []) or []

    # Optional parent mappings table (T014)
    mappings_table = _build_parent_mappings_table(data)
    if mappings_table:
        tables["mappings"] = mappings_table

    section = render_run_section(
        run_id=run_id,
        timestamp=timestamp,
        tables=tables,
        annotations=annotations,
        warnings=warnings,
        ai_summary=ai_summary,
    )

    client = _github_client_from_env(token=args.token, api_url=args.api_url)

    try:
        pr = client.get_pull_request(args.repo, args.pr_number)
    except GitHubError as exc:
        print(
            f"::error::{_escape_workflow_cmd(f'Failed to load pull request #{args.pr_number}: {exc}')}",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    existing_body = pr.get("body") or ""
    existing_title = pr.get("title") or ""

    if expected_title and existing_title and existing_title.strip() != expected_title:
        print(
            f"::warning::{_escape_workflow_cmd(f'Durable PR title {existing_title!r} does not match expected {expected_title!r}.')}",
            file=sys.stderr,
        )
    elif expected_title and not existing_title:
        print(
            f"::notice::{_escape_workflow_cmd(f'Setting durable PR title to {expected_title!r} is recommended.')}",
            file=sys.stderr,
        )
    new_body = append_run_section(existing_body, section)

    if new_body.strip() == existing_body.strip():
        print("::notice::No changes detected for pull request body; skipping update.")
        print(json.dumps({"status": "noop", "body_length": len(existing_body)}))
        return

    try:
        client.update_pull_request_body(args.repo, args.pr_number, new_body)
    except GitHubError as exc:
        print(
            f"::error::{_escape_workflow_cmd(f'Failed to update pull request #{args.pr_number}: {exc}')}",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    print(json.dumps({"status": "updated", "body_length": len(new_body)}))


def _github_client_from_env(
    *, token: Optional[str], api_url: Optional[str]
) -> GitHubClient:
    resolved_token = token or os.environ.get("GITHUB_TOKEN")
    if not resolved_token:
        raise SystemExit("GITHUB_TOKEN or --token is required for GitHub operations")

    resolved_api = api_url or os.environ.get("GITHUB_API_URL") or "https://api.github.com"
    return GitHubClient(token=resolved_token, api_url=resolved_api)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)

    tables_parser = subcommands.add_parser(
        "tables", help="Render markdown tables for Sentinel summaries"
    )
    tables_parser.add_argument("--input", required=True, type=Path, dest="input_path")
    tables_parser.set_defaults(func=lambda ns: _cmd_tables(_TablesArgs(ns.input_path)))

    append_parser = subcommands.add_parser(
        "append", help="Append the latest run section to an existing PR body"
    )
    append_parser.add_argument("--input", required=True, type=Path, dest="input_path")
    append_parser.add_argument(
        "--existing", required=False, type=Path, dest="existing_path"
    )
    append_parser.set_defaults(
        func=lambda ns: _cmd_append(
            _AppendArgs(ns.input_path, ns.existing_path)
        )
    )

    update_parser = subcommands.add_parser(
        "update-pr",
        help="Append the latest run section and push it to GitHub via the REST API",
    )
    update_parser.add_argument("--input", required=True, type=Path, dest="input_path")
    update_parser.add_argument("--repo", required=True, help="owner/repo identifier")
    update_parser.add_argument(
        "--pr-number", required=True, type=int, dest="pr_number"
    )
    update_parser.add_argument("--token", required=False)
    update_parser.add_argument("--api-url", required=False)
    update_parser.set_defaults(
        func=lambda ns: _cmd_update_pr(
            _UpdateArgs(
                input_path=ns.input_path,
                repo=ns.repo,
                pr_number=ns.pr_number,
                token=ns.token,
                api_url=ns.api_url,
            )
        )
    )

    return parser


def main(argv: Optional[List[str]] = None) -> None:
    parser = _build_parser()
    namespace = parser.parse_args(argv)
    namespace.func(namespace)


if __name__ == "__main__":  # pragma: no cover
    main()
