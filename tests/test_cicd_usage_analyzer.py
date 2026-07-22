from __future__ import annotations

from src.analytics.cicd_usage_analyzer import CICDUsageAnalyzer


def test_cicd_metrics_cover_adoption_rates_and_daily_trends() -> None:
    projects = [
        {"id": 1, "name": "api", "path_with_namespace": "apps/api"},
        {"id": 2, "name": "docs", "path_with_namespace": "apps/docs"},
    ]
    pipelines = [
        {
            "id": 1,
            "project_id": 1,
            "status": "success",
            "created_at": "2025-12-20T00:00:00Z",
            "duration": 10,
        },
        {
            "id": 2,
            "project_id": 1,
            "status": "success",
            "created_at": "2025-12-21T00:00:00Z",
            "duration": 20,
        },
        {
            "id": 3,
            "project_id": 1,
            "status": "failed",
            "created_at": "2025-12-21T01:00:00Z",
            "duration": 30,
        },
    ]

    result = CICDUsageAnalyzer().analyze(
        projects, pipelines, now="2026-01-01T00:00:00Z"
    )
    assert result["projects_with_ci_count"] == 1
    assert result["projects_without_ci_count"] == 1
    assert result["ci_cd_adoption_rate"] == 50
    assert result["pipeline_success_rate"] == 66.67
    assert result["pipeline_failure_rate"] == 33.33
    assert result["pipeline_runs_last_30_days"] == 3
    assert len(result["pipeline_trends"]) == 2
    assert result["average_pipeline_duration_seconds"] == 20


def test_old_pipeline_marks_ci_usage_stale() -> None:
    result = CICDUsageAnalyzer(stale_pipeline_days=90).analyze(
        [{"id": 1, "name": "legacy"}],
        [
            {
                "id": 1,
                "project_id": 1,
                "status": "success",
                "created_at": "2020-01-01T00:00:00Z",
            }
        ],
        now="2026-01-01T00:00:00Z",
    )
    assert result["stale_ci_project_count"] == 1

