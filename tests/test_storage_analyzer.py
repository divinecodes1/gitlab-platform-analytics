from __future__ import annotations

from src.analytics.storage_analyzer import MEBIBYTE, StorageAnalyzer


def test_storage_analysis_finds_large_projects_and_stale_artifacts() -> None:
    projects = [
        {
            "id": 1,
            "name": "large-service",
            "path_with_namespace": "platform/large-service",
            "namespace": {"full_path": "platform"},
            "statistics": {
                "repository_size": 600 * MEBIBYTE,
                "storage_size": 700 * MEBIBYTE,
                "job_artifacts_size": 100 * MEBIBYTE,
            },
        }
    ]
    artifacts = [
        {
            "id": 11,
            "project_id": 1,
            "filename": "old.zip",
            "size": 25 * MEBIBYTE,
            "created_at": "2025-01-01T00:00:00Z",
            "expire_at": None,
        },
        {
            "id": 12,
            "project_id": 1,
            "filename": "new.zip",
            "size": 5 * MEBIBYTE,
            "created_at": "2025-12-25T00:00:00Z",
        },
    ]

    result = StorageAnalyzer(
        large_repository_threshold_mb=500,
        stale_artifact_days=90,
        large_artifact_threshold_mb=10,
        excessive_artifact_storage_mb=20,
    ).analyze(projects, artifacts, now="2026-01-01T00:00:00Z")

    assert result["large_repository_count"] == 1
    assert result["stale_artifact_count"] == 1
    assert result["large_artifact_count"] == 1
    assert result["artifact_heavy_project_count"] == 1
    assert result["artifact_retention_issue_count"] == 2
    assert result["storage_cleanup_potential_mb"] == 25
    assert result["stale_artifacts"][0]["artifact_age_days"] == 365
    assert result["storage_by_namespace"][0]["namespace"] == "platform"
    assert result["projects"][0]["artifact_count"] == 2


def test_expired_artifact_is_stale_even_when_recent() -> None:
    artifact = {
        "id": 1,
        "size": 10,
        "created_at": "2025-12-31T00:00:00Z",
        "expire_at": "2025-12-31T12:00:00Z",
    }
    result = StorageAnalyzer(stale_artifact_days=90).assess_artifact(
        artifact, now="2026-01-01T00:00:00Z"
    )
    assert result["stale"] and result["expired"]
