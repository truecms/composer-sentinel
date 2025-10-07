"""GitHub Action summary rendering (placeholder)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Mapping


PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
SPEC_ROOT = REPO_ROOT / "specs" / "003-i-need-to"

SUMMARY_TEMPLATE_PATH = SPEC_ROOT / "contracts" / "action-summary-template.md"


def render_action_summary(
    session: Mapping[str, object],
    snapshot: Mapping[str, object],
    investigation_steps: Iterable[Mapping[str, object]],
    log_path: Path,
) -> str:
    """Render the GitHub Action summary Markdown.

    Concrete logic lands with task T021; until then the function raises to keep
    the new contract tests in a red state.
    """

    raise NotImplementedError("Summary rendering will be implemented in T021")
