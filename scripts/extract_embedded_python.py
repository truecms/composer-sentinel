#!/usr/bin/env python3
"""Extract Python heredocs from the shell scripts so CI can lint them.

Interim tooling for issue #41 phase 1: the embedded Python cannot be linted in
place, so every ``python3 ... <<'DELIM'`` heredoc in any tracked ``*.sh`` /
``*.bash`` file is written to ``<out_dir>/<script>__<n>.py``. Leading blank
lines keep the line numbers aligned with the original shell file. Remove this
once phase 2 moves the code into a package (see docs/refactor-plan.md).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "smoke-nogit", "node_modules", "vendor", ".venv", "venv"}
START = re.compile(r"\bpython3?\b.*<<(-?)\s*(['\"]?)(\w+)\2")


def find_scripts(root: Path) -> list[Path]:
    scripts = []
    for pattern in ("*.sh", "*.bash"):
        for path in root.rglob(pattern):
            if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
                continue
            scripts.append(path)
    return sorted(scripts)


def extract(root: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for script in find_scripts(root):
        rel = script.relative_to(root).as_posix()
        lines = script.read_text(encoding="utf-8").splitlines()
        block: list[str] | None = None
        delim = ""
        strip_tabs = False
        start_line = 0
        count = 0
        for idx, line in enumerate(lines, start=1):
            if block is None:
                match = START.search(line)
                if match:
                    strip_tabs = match.group(1) == "-"
                    delim = match.group(3)
                    block = []
                    start_line = idx
                continue
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate == delim:
                count += 1
                target = out_dir / f"{rel.replace('/', '__')}__{count}.py"
                target.write_text("\n" * start_line + "\n".join(block) + "\n", encoding="utf-8")
                written.append(target)
                block = None
                continue
            block.append(candidate)
        if block is not None:
            raise SystemExit(f"Unterminated {delim} heredoc in {rel} starting at line {start_line}")
    return written


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else root / ".embedded-python"
    written = extract(root, out_dir)
    if not written:
        raise SystemExit("No embedded Python heredocs found; check the extractor pattern")
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
