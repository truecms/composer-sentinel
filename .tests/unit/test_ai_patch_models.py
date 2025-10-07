import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ai_patch_recovery.models.session import (  # noqa: E402
    AIPatchInvestigationSession,
    SessionStatus,
)
from ai_patch_recovery.models.step import (  # noqa: E402
    InvestigationAction,
    InvestigationOutcome,
    InvestigationStep,
)
from ai_patch_recovery.models.candidate import (  # noqa: E402
    PatchAdjustmentCandidate,
)
from ai_patch_recovery.models.summary import (  # noqa: E402
    ActionSummarySnapshot,
)


@pytest.fixture
def sample_timestamps():
    created = datetime(2025, 10, 7, 12, 0, tzinfo=timezone.utc)
    completed = datetime(2025, 10, 7, 12, 5, tzinfo=timezone.utc)
    return created, completed


def test_session_serialisation_round_trip(sample_timestamps):
    created_at, completed_at = sample_timestamps
    session = AIPatchInvestigationSession(
        session_id=uuid4(),
        composer_command="composer require drupal/core:^10",
        failure_signature="deadbeef",
        policy_context={"project_type": "drupal", "allow_major": False},
        status=SessionStatus.PENDING,
        retries_used=1,
        created_at=created_at,
        completed_at=completed_at,
        summary_reference="actions://summary/123",
    )

    serialised = session.to_dict()
    assert serialised["session_id"] == str(session.session_id)
    assert serialised["status"] == SessionStatus.PENDING.value
    assert serialised["created_at"] == created_at.isoformat()
    assert serialised["completed_at"] == completed_at.isoformat()

    round_tripped = AIPatchInvestigationSession.from_dict(serialised)
    assert round_tripped == session


def test_session_serialisation_handles_optional_fields(sample_timestamps):
    created_at, _ = sample_timestamps
    session = AIPatchInvestigationSession(
        session_id=uuid4(),
        composer_command="composer update drupal/core --with-all-dependencies",
        failure_signature="cafebabe",
        policy_context={"project_type": "drupal", "allow_major": False},
        status=SessionStatus.SKIPPED_NO_KEY,
        retries_used=0,
        created_at=created_at,
        completed_at=None,
        summary_reference=None,
    )

    serialised = session.to_dict()
    assert serialised["completed_at"] is None
    assert serialised["summary_reference"] is None

    round_tripped = AIPatchInvestigationSession.from_dict(serialised)
    assert round_tripped == session


def test_investigation_step_round_trip():
    timestamp = datetime(2025, 10, 7, 12, 1, tzinfo=timezone.utc)
    step = InvestigationStep(
        session_id=uuid4(),
        timestamp=timestamp,
        action=InvestigationAction.SEARCH,
        outcome=InvestigationOutcome.SUCCESS,
        input_excerpt="composer require drupal/core:^10",
        details="Found upstream issue merged",
        sources=["https://www.drupal.org/project/drupal/issues/123"],
        file_changes=[
            {
                "path": "composer.json",
                "change_type": "modify",
                "description": "Removed outdated patch",
            }
        ],
        error_code=None,
    )

    serialised = step.to_dict()
    assert serialised["action"] == InvestigationAction.SEARCH.value
    assert serialised["outcome"] == InvestigationOutcome.SUCCESS.value

    round_tripped = InvestigationStep.from_dict(serialised)
    assert round_tripped == step


def test_investigation_step_defaults_to_empty_collections():
    timestamp = datetime(2025, 10, 7, 12, 2, tzinfo=timezone.utc)
    step = InvestigationStep(
        session_id=uuid4(),
        timestamp=timestamp,
        action=InvestigationAction.RETRY_COMPOSER,
        outcome=InvestigationOutcome.WARNING,
        input_excerpt="composer require foo/bar",
        details="Retry hit rate limit",
        sources=None,
        file_changes=None,
        error_code="OPENAI_RATE_LIMIT",
    )

    serialised = step.to_dict()
    assert serialised["sources"] == []
    assert serialised["file_changes"] == []

    round_tripped = InvestigationStep.from_dict(serialised)
    assert round_tripped.sources == []
    assert round_tripped.file_changes == []


def test_patch_adjustment_candidate_round_trip():
    candidate = PatchAdjustmentCandidate(
        session_id=uuid4(),
        original_patch_url="https://www.drupal.org/files/issues/123.diff",
        replacement_patch_url="https://www.drupal.org/files/issues/456.diff",
        requires_major_change=False,
        verification_notes="Patch merged upstream; safe to remove",
        composer_commands=[
            "composer remove drupal/some-module --update-with-dependencies",
            "composer require drupal/core:^10",
        ],
    )

    serialised = candidate.to_dict()
    assert serialised["requires_major_change"] is False
    assert serialised["composer_commands"][0].startswith("composer")

    round_tripped = PatchAdjustmentCandidate.from_dict(serialised)
    assert round_tripped == candidate


def test_patch_adjustment_candidate_allows_null_replacement():
    candidate = PatchAdjustmentCandidate(
        session_id=uuid4(),
        original_patch_url="https://www.drupal.org/files/issues/123.diff",
        replacement_patch_url=None,
        requires_major_change=True,
        verification_notes="Upgrade would exceed policy",
        composer_commands=["composer remove drupal/some-module"],
    )

    serialised = candidate.to_dict()
    assert serialised["replacement_patch_url"] is None
    round_tripped = PatchAdjustmentCandidate.from_dict(serialised)
    assert round_tripped == candidate


def test_action_summary_snapshot_round_trip():
    snapshot = ActionSummarySnapshot(
        session_id=uuid4(),
        ai_used=True,
        retry_result="succeeded",
        findings=["Removed merged patch"],
        links=["https://www.drupal.org/project/drupal/issues/123"],
        manual_follow_up=["Verify deployment"],
        log_excerpt="Entry #3",
    )

    serialised = snapshot.to_dict()
    assert serialised["ai_used"] is True
    assert serialised["findings"] == ["Removed merged patch"]

    round_tripped = ActionSummarySnapshot.from_dict(serialised)
    assert round_tripped == snapshot


def test_action_summary_snapshot_defaults_lists_when_missing():
    snapshot = ActionSummarySnapshot(
        session_id=uuid4(),
        ai_used=False,
        retry_result="skipped",
        findings=None,
        links=None,
        manual_follow_up=None,
        log_excerpt=None,
    )

    serialised = snapshot.to_dict()
    assert serialised["findings"] == []
    assert serialised["links"] == []
    assert serialised["manual_follow_up"] == []

    round_tripped = ActionSummarySnapshot.from_dict(serialised)
    assert round_tripped.findings == []
    assert round_tripped.links == []
    assert round_tripped.manual_follow_up == []


def test_enum_values_are_stable():
    assert SessionStatus.PENDING.value == "pending"
    assert SessionStatus.RETRIED_SUCCESS.value == "retried-success"
    assert SessionStatus.MANUAL_NEEDED.value == "manual-needed"
    assert SessionStatus.SKIPPED_NO_KEY.value == "skipped-no-key"
    assert SessionStatus.SKIPPED_POLICY.value == "skipped-policy"

    assert InvestigationAction.SEARCH.value == "search"
    assert InvestigationAction.FETCH_URL.value == "fetch-url"
    assert InvestigationAction.APPLY_CHANGE.value == "apply-change"
    assert InvestigationAction.RETRY_COMPOSER.value == "retry-composer"
    assert InvestigationAction.SUMMARY.value == "summary"

    assert InvestigationOutcome.SUCCESS.value == "success"
    assert InvestigationOutcome.WARNING.value == "warning"
    assert InvestigationOutcome.ERROR.value == "error"
