from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from models.schemas import (
    WorkshopType,
    WorkshopStage,
    WorkshopSessionStatus,
    WorkshopSubstepStatus,
    GateMode,
    ReviewMode,
    WorkshopSubstep,
    WorkshopSession,
    WorkshopHubItem,
    ReviewComment,
    WorkshopStartRequest,
    StartRequest,
    WorkshopContinueRequest,
    ContinueRequest,
    WorkshopRunSubstepRequest,
    RunSubstepRequest,
    WorkshopPatchSubstepRequest,
    PatchSubstepRequest,
    ReviewCommentCreateRequest,
    ReviewCommentCreate,
    WorkshopDispatchRequest,
    DispatchRequest,
    WorkshopAutorunRequest,
    AutorunRequest,
    WorkshopQueuePatchRequest,
    QueuePatchRequest,
    PerformanceInsight,
    AgentConfig,
    AgentConfigPatch,
    AgentDecision,
    BrandRule,
)


def test_workshop_enums():
    assert WorkshopType.EDITORIAL_PLANNER == "editorial_planner"
    assert WorkshopType.RAPID_REACTION == "rapid_reaction"
    assert WorkshopType.DAILY_STORIES == "daily_stories"
    assert WorkshopType.REPURPOSING_EVERGREEN == "repurposing_evergreen"
    assert WorkshopType.RADAR_INTELLIGENCE == "radar_intelligence"

    assert WorkshopStage.INPUT == "input"
    assert WorkshopStage.FABRICATION == "fabrication"
    assert WorkshopStage.REVIEW == "review"
    assert WorkshopStage.DESTINATION == "destination"

    assert WorkshopSessionStatus.QUEUED == "queued"
    assert WorkshopSessionStatus.RUNNING == "running"
    assert WorkshopSessionStatus.PAUSED == "paused"
    assert WorkshopSessionStatus.REVIEW == "review"
    assert WorkshopSessionStatus.READY == "ready"
    assert WorkshopSessionStatus.STORED == "stored"
    assert WorkshopSessionStatus.DISPATCHED == "dispatched"
    assert WorkshopSessionStatus.FAILED == "failed"
    assert WorkshopSessionStatus.DISCARDED == "discarded"

    assert WorkshopSubstepStatus.PENDING == "pending"
    assert WorkshopSubstepStatus.RUNNING == "running"
    assert WorkshopSubstepStatus.DONE == "done"
    assert WorkshopSubstepStatus.REVIEW == "review"
    assert WorkshopSubstepStatus.ERROR == "error"
    assert WorkshopSubstepStatus.SKIPPED == "skipped"

    assert GateMode.AUTO == "auto"
    assert GateMode.REVIEW == "review"
    assert GateMode.ON_ISSUE == "on_issue"

    assert ReviewMode.ALWAYS == "always"
    assert ReviewMode.ON_ISSUE == "on_issue"
    assert ReviewMode.NONE == "none"


def test_workshop_substep_and_session_schemas():
    substep = WorkshopSubstep(
        position=1,
        step_key="plan",
        status=WorkshopSubstepStatus.RUNNING,
        payload={"draft": True},
        decision_ids=[101, 102],
    )
    assert substep.position == 1
    assert substep.step_key == "plan"
    assert substep.status == WorkshopSubstepStatus.RUNNING
    assert substep.decision_ids == [101, 102]

    comment = ReviewComment(
        piece_ref="post_0",
        body="Hacer el gancho más directo",
        rule_id=5,
    )
    assert comment.piece_ref == "post_0"
    assert comment.rule_id == 5

    session = WorkshopSession(
        account_id=1,
        workshop_type=WorkshopType.DAILY_STORIES,
        substeps=[substep],
        review_comments=[comment],
    )
    assert session.account_id == 1
    assert session.workshop_type == WorkshopType.DAILY_STORIES
    assert session.stage == WorkshopStage.INPUT
    assert session.status == WorkshopSessionStatus.RUNNING
    assert len(session.substeps) == 1
    assert len(session.review_comments) == 1


def test_workshop_hub_item():
    hub_item = WorkshopHubItem(
        workshop_type=WorkshopType.EDITORIAL_PLANNER,
        autorun=True,
        state="running",
        substep_progress="paso 2 de 4",
        queue_count=0,
        stored_count=2,
    )
    assert hub_item.workshop_type == WorkshopType.EDITORIAL_PLANNER
    assert hub_item.autorun is True
    assert hub_item.substep_progress == "paso 2 de 4"


def test_workshop_request_validation():
    # Start
    start_req = WorkshopStartRequest(account_id=1, workshop_type=WorkshopType.RAPID_REACTION)
    assert start_req == StartRequest(account_id=1, workshop_type=WorkshopType.RAPID_REACTION)

    # Continue
    cont_req = WorkshopContinueRequest(payload={"selected_angle": 1})
    assert cont_req == ContinueRequest(payload={"selected_angle": 1})

    # RunSubstep instructions limit <= 500
    run_req = WorkshopRunSubstepRequest(slot_index=0, custom_instructions="A" * 500)
    assert run_req == RunSubstepRequest(slot_index=0, custom_instructions="A" * 500)
    with pytest.raises(ValidationError):
        WorkshopRunSubstepRequest(custom_instructions="A" * 501)

    # PatchSubstep
    patch_req = WorkshopPatchSubstepRequest(payload={"revised": True})
    assert patch_req == PatchSubstepRequest(payload={"revised": True})

    # ReviewCommentCreate body limit <= 1000
    rev_req = ReviewCommentCreateRequest(piece_ref="p1", body="B" * 1000, regenerate=True)
    assert rev_req == ReviewCommentCreate(piece_ref="p1", body="B" * 1000, regenerate=True)
    with pytest.raises(ValidationError):
        ReviewCommentCreateRequest(piece_ref="p1", body="B" * 1001)

    # Dispatch including in_2h
    disp_req = WorkshopDispatchRequest(dispatch_action="in_2h")
    assert disp_req == DispatchRequest(dispatch_action="in_2h")
    with pytest.raises(ValidationError):
        WorkshopDispatchRequest(dispatch_action="invalid_action")  # type: ignore

    # Autorun
    auto_req = WorkshopAutorunRequest(
        account_id=1, workshop_type=WorkshopType.DAILY_STORIES, enabled=True
    )
    assert auto_req == AutorunRequest(
        account_id=1, workshop_type=WorkshopType.DAILY_STORIES, enabled=True
    )

    # QueuePatch
    q_req = WorkshopQueuePatchRequest(position=2, remove=False)
    assert q_req == QueuePatchRequest(position=2, remove=False)


def test_performance_insight_schema():
    now = datetime.now(timezone.utc)
    insight = PerformanceInsight(
        account_id=1,
        insight_type="format_traction",
        insight_key="reels_outlier",
        title="Reels con alta tracción",
        summary="Los Reels superan en un 40% a la media",
        confidence_score=0.85,
        expires_at=now,
    )
    assert insight.confidence_score == 0.85
    assert insight.insight_type == "format_traction"

    # Confidence score bounds [0.0, 1.0]
    with pytest.raises(ValidationError):
        PerformanceInsight(
            account_id=1,
            insight_type="format_traction",
            insight_key="k",
            title="t",
            summary="s",
            confidence_score=1.5,
            expires_at=now,
        )


def test_agent_config_and_decision_extensions():
    # AgentConfig auto_tuning_enabled defaults to False
    config = AgentConfig()
    assert config.auto_tuning_enabled is False

    patch = AgentConfigPatch(auto_tuning_enabled=True)
    assert patch.auto_tuning_enabled is True

    # AgentDecision supports auto_applied, dismissed, previous_value, substep_id
    decision_auto = AgentDecision(
        account_id=1,
        decision_type="schedule_tuning",
        status="auto_applied",
        previous_value={"best_times": ["09:00"]},
        substep_id=42,
    )
    assert decision_auto.status == "auto_applied"
    assert decision_auto.previous_value == {"best_times": ["09:00"]}
    assert decision_auto.substep_id == 42

    decision_dismissed = AgentDecision(
        account_id=1,
        decision_type="schedule_tuning",
        status="dismissed",
    )
    assert decision_dismissed.status == "dismissed"


def test_brand_rule_workshop_scope():
    # None = regla global; un taller válido acota la regla a ese taller
    global_rule = BrandRule(account_id=1, rule_type="tone", rule_text="Tutea siempre")
    assert global_rule.workshop_type is None

    scoped = BrandRule(
        account_id=1,
        rule_type="format",
        rule_text="Stories de 3 pantallas",
        workshop_type="daily_stories",
    )
    assert scoped.workshop_type == WorkshopType.DAILY_STORIES

    with pytest.raises(ValidationError):
        BrandRule(account_id=1, rule_type="tone", rule_text="x", workshop_type="otro_taller")
