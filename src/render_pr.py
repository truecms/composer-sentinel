#!/usr/bin/env python3
"""Utilities for rendering Composer Sentinel pull request summaries."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

ResolvedEntry = Dict[str, str]
SkippedEntry = Dict[str, str]
UnknownEntry = Dict[str, str]


def build_pr_tables(
    resolved: Iterable[ResolvedEntry],
    skipped: Iterable[SkippedEntry],
    unknown: Iterable[UnknownEntry],
) -> Dict[str, str]:
    """Return Markdown tables for resolved, skipped, and unknown advisories."""

    resolved_rows = [
        [
            entry.get("package", ""),
            entry.get("advisory_id", ""),
            entry.get("from_version", ""),
            entry.get("to_version", ""),
            entry.get("severity", ""),
            entry.get("rationale", ""),
        ]
        for entry in resolved
    ]

    skipped_rows = [
        [
            entry.get("package", ""),
            entry.get("advisory_id", ""),
            entry.get("reason", ""),
            entry.get("justification", ""),
        ]
        for entry in skipped
    ]

    unknown_rows = [
        [
            entry.get("package", ""),
            entry.get("advisory_id", ""),
            entry.get("recommended", ""),
            entry.get("notes", ""),
        ]
        for entry in unknown
    ]

    return {
        "resolved": _render_table(
            ["Package", "Advisory", "From", "To", "Severity", "Notes"],
            resolved_rows,
        ),
        "skipped": _render_table(
            ["Package", "Advisory", "Reason", "Justification"],
            skipped_rows,
        ),
        "unknown": _render_table(
            ["Package", "Advisory", "Recommended", "Notes"],
            unknown_rows,
        ),
    }


def render_run_section(
    *,
    run_id: str,
    timestamp: Optional[str],
    tables: Dict[str, str],
    annotations: Iterable[str] = (),
    warnings: Iterable[str] = (),
) -> str:
    """Render a markdown section summarising a Sentinel run."""

    ts = timestamp or datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat()

    lines: List[str] = [
        f"## Sentinel Run {run_id} ({ts})",
        "",
        tables.get("resolved", ""),
        "",
        tables.get("skipped", ""),
        "",
        tables.get("unknown", ""),
    ]

    annotations = [item for item in annotations if item]
    warnings = [item for item in warnings if item]

    if annotations:
        lines.extend(["", "### Annotations"])
        lines.extend(f"- {item}" for item in annotations)

    if warnings:
        lines.extend(["", "### Warnings"])
        lines.extend(f"- {item}" for item in warnings)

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


def _render_table(headers: List[str], rows: List[List[str]]) -> str:
    """Create a markdown table from the provided rows."""

    header_line = "| " + " | ".join(headers) + " |"
    separator_line = "| " + " | ".join(["---"] * len(headers)) + " |"

    if not rows:
        rows = [["None"] + [""] * (len(headers) - 1)]

    rendered_rows = ["| " + " | ".join(str(value) for value in row) + " |" for row in rows]
    return "\n".join([header_line, separator_line, *rendered_rows])


def _load_json(path: Path) -> Dict[str, object]:
    return json.loads(path.read_text())


def _infer_lists(data: Dict[str, object]) -> Dict[str, List[Dict[str, str]]]:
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

    return {
        "resolved": list(resolved or []),
        "skipped": list(skipped or []),
        "unknown": list(unknown or []),
    }


def _cmd_tables(args: _TablesArgs) -> None:
    data = _load_json(args.input_path)
    lists = _infer_lists(data)
    tables = build_pr_tables(lists["resolved"], lists["skipped"], lists["unknown"])
    print(json.dumps(tables))


def _cmd_append(args: _AppendArgs) -> None:
    data = _load_json(args.input_path)
    lists = _infer_lists(data)
    tables = build_pr_tables(lists["resolved"], lists["skipped"], lists["unknown"])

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

    annotations = []
    summary = data.get("summary")
    if isinstance(summary, dict):
        annotations = summary.get("annotations", []) or []

    warnings = data.get("warnings", []) or []

    section = render_run_section(
        run_id=run_id,
        timestamp=timestamp,
        tables=tables,
        annotations=annotations,
        warnings=warnings,
    )

    existing_body = ""
    if args.existing_path and args.existing_path.exists():
        existing_body = args.existing_path.read_text()

    new_body = append_run_section(existing_body, section)
    print(new_body)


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

    return parser


def main(argv: Optional[List[str]] = None) -> None:
    parser = _build_parser()
    namespace = parser.parse_args(argv)
    namespace.func(namespace)


if __name__ == "__main__":  # pragma: no cover
    main()
