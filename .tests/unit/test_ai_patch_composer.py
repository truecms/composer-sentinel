import sys
from pathlib import Path
from uuid import uuid4

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ai_patch_recovery.composer import (  # noqa: E402
    GuardrailViolation,
    build_composer_command_sequence,
)
from ai_patch_recovery.models.candidate import (  # noqa: E402
    PatchAdjustmentCandidate,
)


@pytest.fixture
def base_candidate():
    return PatchAdjustmentCandidate(
        session_id=uuid4(),
        original_patch_url="https://www.drupal.org/files/issues/123.diff",
        replacement_patch_url="https://www.drupal.org/files/issues/456.diff",
        requires_major_change=False,
        verification_notes="Patch updated upstream",
        composer_commands=[
            "composer remove drupal/legacy-module --update-with-dependencies",
        ],
    )


def test_guardrails_block_major_version_changes(base_candidate):
    risky_candidate = PatchAdjustmentCandidate(
        session_id=base_candidate.session_id,
        original_patch_url=base_candidate.original_patch_url,
        replacement_patch_url=base_candidate.replacement_patch_url,
        requires_major_change=True,
        verification_notes=base_candidate.verification_notes,
        composer_commands=base_candidate.composer_commands,
    )

    with pytest.raises(GuardrailViolation) as exc:
        build_composer_command_sequence(
            original_command="composer require drupal/core:^10",
            candidate=risky_candidate,
            allow_major=False,
        )

    assert "major version" in str(exc.value)


def test_guardrails_allow_major_change_when_policy_permits(base_candidate):
    commands = build_composer_command_sequence(
        original_command="composer require drupal/core:^10",
        candidate=base_candidate,
        allow_major=True,
    )

    assert commands[0].startswith("composer remove drupal/legacy-module")
    assert commands[-1] == "composer require drupal/core:^10"


def test_original_command_appended_even_without_candidate_commands():
    empty_candidate = PatchAdjustmentCandidate(
        session_id=uuid4(),
        original_patch_url="https://www.drupal.org/files/issues/789.diff",
        replacement_patch_url=None,
        requires_major_change=False,
        verification_notes="Patch merged upstream; removal only",
        composer_commands=[],
    )

    commands = build_composer_command_sequence(
        original_command="composer update drupal/core --with-all-dependencies",
        candidate=empty_candidate,
        allow_major=False,
    )

    assert commands == [
        "composer update drupal/core --with-all-dependencies",
    ]
