#!/usr/bin/env python3
"""Extract Python heredocs from the shell scripts so CI can lint them.

Interim tooling for issue #41 phase 1: the embedded Python cannot be linted in
place, so each ``python3 - ... <<'PY'`` block is written to
``<out_dir>/<script>__<n>.py`` with leading blank lines that keep the line
numbers aligned with the original shell file. Remove this once phase 2 moves
the code into a package (see docs/refactor-plan.md).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SCRIPTS = ["entrypoint.sh", "src/sentinel.sh", "src/automerge.sh", "src/sync.sh"]
START = re.compile(r"python3\s+-.*<<\s*'PY'\s*$")


def extract(root: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for rel in SCRIPTS:
        lines = (root / rel).read_text(encoding="utf-8").splitlines()
        block: list[str] | None = None
        start_line = 0
        count = 0
        for idx, line in enumerate(lines, start=1):
            if block is None:
                if START.search(line):
                    block = []
                    start_line = idx
                continue
            if line == "PY":
                count += 1
                target = out_dir / f"{rel.replace('/', '__')}__{count}.py"
                target.write_text("\n" * start_line + "\n".join(block) + "\n", encoding="utf-8")
                written.append(target)
                block = None
                continue
            block.append(line)
        if block is not None:
            raise SystemExit(f"Unterminated PY heredoc in {rel} starting at line {start_line}")
    return written


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else root / ".embedded-python"
    for path in extract(root, out_dir):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
