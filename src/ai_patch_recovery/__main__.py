"""Module entrypoint for `python -m ai_patch_recovery`."""

import sys
from typing import Sequence

from .orchestrator import main as orchestrator_main


def main(argv: Sequence[str] | None = None) -> int:
    """Delegate execution to the orchestrator module."""

    return orchestrator_main(argv)


if __name__ == "__main__":  # pragma: no cover - thin wrapper
    sys.exit(main(sys.argv[1:]))
