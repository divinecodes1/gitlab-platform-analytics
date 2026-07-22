from __future__ import annotations

from src.analytics.inactive_project_detector import InactiveProjectDetector


NOW = "2026-01-01T00:00:00Z"


def test_old_project_is_flagged_with_risk_and_reasons() -> None:
    detector = InactiveProjectDetector(inactivity_days=90)
    findings = detector.detect(
        [
            {
                "id": 1,
                "name": "legacy-payments",
                "path_with_namespace": "finance/legacy-payments",
                "last_activity_at": "2025-05-01T00:00:00Z",
                "open_issues_count": 0,
            }
        ],
        now=NOW,
    )

    assert len(findings) == 1
    assert findings[0]["days_inactive"] == 245
    assert findings[0]["risk"] == "Medium"
    assert "No open merge requests" in findings[0]["reasons"]


def test_recent_pipeline_prevents_false_inactive_result() -> None:
    detector = InactiveProjectDetector(inactivity_days=90)
    project = {
        "id": 1,
        "name": "service",
        "path_with_namespace": "platform/service",
        "last_activity_at": "2024-01-01T00:00:00Z",
    }
    pipeline = {
        "id": 10,
        "project_id": 1,
        "status": "success",
        "updated_at": "2025-12-20T00:00:00Z",
    }

    assessment = detector.assess([project], pipelines=[pipeline], now=NOW)[0]
    assert assessment["inactive"] is False
    assert assessment["days_inactive"] == 12


def test_open_work_can_be_configured_to_block_inactive_classification() -> None:
    project = {
        "id": 1,
        "name": "service",
        "last_activity_at": "2020-01-01T00:00:00Z",
        "open_merge_requests_count": 1,
    }
    finding = InactiveProjectDetector(
        90, require_no_open_work=True
    ).assess([project], now=NOW)[0]
    assert finding["inactive"] is False
    assert finding["warnings"] == ["1 open merge request(s)"]

