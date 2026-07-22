from __future__ import annotations

from datetime import UTC, datetime

from src.collectors.artifact_collector import normalize_artifacts
from src.collectors.gitlab_collector import normalize_project
from src.models import Artifact, Branch, Pipeline, Project, parse_datetime


def test_parse_datetime_normalizes_offsets_and_naive_values_to_utc() -> None:
    assert parse_datetime("2025-02-01T12:00:00+02:00") == datetime(2025, 2, 1, 10, tzinfo=UTC)
    assert parse_datetime("2025-02-01T10:00:00Z").tzinfo is UTC
    assert parse_datetime(datetime(2025, 2, 1, 10)).tzinfo is UTC
    try:
        parse_datetime("last Tuesday")
    except ValueError as exc:
        assert "ISO-8601" in str(exc)
    else:
        raise AssertionError("invalid datetime must raise ValueError")


def test_models_normalize_gitlab_payloads_and_serialize_dates() -> None:
    project = Project.from_gitlab(
        {
            "id": 7,
            "name": "payments",
            "path_with_namespace": "platform/payments",
            "namespace": {"full_path": "platform"},
            "last_activity_at": "2025-01-01T00:00:00Z",
            "statistics": {
                "repository_size": 1024,
                "storage_size": 4096,
                "job_artifacts_size": 2048,
            },
            "open_issues_count": 2,
        }
    )
    pipeline = Pipeline.from_gitlab(
        {"id": 8, "status": "SUCCESS", "created_at": "2025-01-02T00:00:00Z"},
        project_id=project.id,
    )
    artifact = Artifact.from_gitlab(
        {
            "id": 9,
            "name": "build",
            "artifacts_file": {"filename": "build.zip", "size": 512},
            "created_at": "2025-01-02T00:00:00Z",
        },
        project_id=project.id,
    )
    branch = Branch.from_gitlab(
        {
            "name": "main",
            "default": True,
            "commit": {
                "id": "abc",
                "committed_date": "2025-01-03T00:00:00Z",
            },
        },
        project_id=project.id,
    )

    assert project.namespace == "platform"
    assert project.repository_size == 1024
    assert project.artifacts_size == 2048
    assert project.open_issue_count == 2
    assert pipeline.project_id == 7 and pipeline.status == "success"
    assert artifact.filename == "build.zip" and artifact.size == 512
    assert branch.default and branch.commit_id == "abc"
    assert project.to_dict()["last_activity_at"] == "2025-01-01T00:00:00Z"
    assert "raw" not in project.to_dict()


def test_models_accept_the_collectors_stable_offline_schema() -> None:
    project_record = normalize_project(
        {
            "id": 42,
            "name": "api",
            "path_with_namespace": "platform/api",
            "statistics": {
                "repository_size": 100,
                "storage_size": 150,
                "job_artifacts_size": 50,
            },
        }
    )
    artifact_record = normalize_artifacts(
        {
            "id": 7,
            "name": "build",
            "created_at": "2025-01-01T00:00:00Z",
            "artifacts_expire_at": "2025-02-01T00:00:00Z",
            "artifacts": [{"file_type": "archive", "filename": "build.zip", "size": 25}],
        },
        project_id=42,
    )[0]

    project = Project.from_gitlab(project_record)
    artifact = Artifact.from_gitlab(artifact_record)
    assert project.artifacts_size == 50
    assert artifact.size == 25
    assert artifact.expire_at == datetime(2025, 2, 1, tzinfo=UTC)
