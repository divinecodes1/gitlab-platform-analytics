from __future__ import annotations

from src.analytics.platform_usage_analyzer import (
    PlatformUsageAnalyzer,
    calculate_cleanup_score,
)
from src.analytics.storage_analyzer import MEBIBYTE


def test_platform_analyzer_aggregates_kpis_and_ranks_cleanup() -> None:
    projects = [
        {
            "id": 1,
            "name": "auth-service",
            "path_with_namespace": "platform/auth-service",
            "namespace": {"full_path": "platform"},
            "last_activity_at": "2020-01-01T00:00:00Z",
            "statistics": {"repository_size": 600 * MEBIBYTE},
        },
        {
            "id": 2,
            "name": "auth-service-old",
            "path_with_namespace": "platform/auth-service-old",
            "namespace": {"full_path": "platform"},
            "last_activity_at": "2020-01-01T00:00:00Z",
        },
        {
            "id": 3,
            "name": "active-worker",
            "path_with_namespace": "platform/active-worker",
            "namespace": {"full_path": "platform"},
            "last_activity_at": "2025-12-30T00:00:00Z",
        },
    ]
    pipelines = [
        {
            "id": 31,
            "project_id": 3,
            "status": "success",
            "created_at": "2025-12-30T00:00:00Z",
        }
    ]
    artifacts = [
        {
            "id": 10,
            "project_id": 1,
            "size": 300 * MEBIBYTE,
            "created_at": "2020-01-01T00:00:00Z",
        }
    ]

    result = PlatformUsageAnalyzer().analyze(
        projects,
        pipelines,
        artifacts,
        now="2026-01-01T00:00:00Z",
    )
    assert result["kpis"]["total_projects_analyzed"] == 3
    assert result["kpis"]["inactive_projects"] == 2
    assert result["kpis"]["duplicate_repository_pairs"] == 1
    assert result["kpis"]["projects_without_ci"] == 2
    assert result["kpis"]["stale_artifacts"] == 1
    assert result["cleanup_candidates"][0]["project_id"] == 1
    assert result["cleanup_candidates"][0]["requires_owner_approval"] is True


def test_cleanup_score_is_bounded_and_explainable() -> None:
    score = calculate_cleanup_score(
        days_inactive=500,
        inactive=True,
        duplicate=True,
        large_repository=True,
        stale_artifact_bytes=10_000_000_000,
        without_ci=True,
        archived=True,
    )
    assert score == 100

