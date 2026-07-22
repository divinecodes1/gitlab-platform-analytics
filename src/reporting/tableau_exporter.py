"""Create stable, flat CSV datasets that Tableau can ingest directly."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.reporting.common import as_mapping, first, nested
from src.reporting.csv_reporter import write_csv

PROJECT_FIELDS = [
    "project_id",
    "project_name",
    "namespace",
    "visibility",
    "created_at",
    "last_activity_at",
    "repository_size_mb",
    "storage_size_mb",
    "artifact_size_mb",
    "branch_count",
    "tag_count",
    "commit_count",
    "pipeline_count",
    "pipeline_success_rate",
    "has_ci",
    "open_merge_requests",
    "open_issues",
    "inactive",
    "days_inactive",
    "cleanup_score",
    "cleanup_priority",
    "recent_commit_count",
]

PIPELINE_FIELDS = [
    "date",
    "pipeline_count",
    "success_count",
    "failed_count",
    "success_rate",
    "failure_rate",
    "status_counts",
]

CLEANUP_FIELDS = [
    "candidate_type",
    "project_id",
    "project_name",
    "namespace",
    "risk",
    "cleanup_score",
    "estimated_reclaim_mb",
    "reason",
    "recommendation",
    "requires_approval",
]


def _project_rows(analysis: Mapping[str, Any]) -> list[dict[str, Any]]:
    source = analysis.get("project_usage") or analysis.get("projects") or []
    if not isinstance(source, Sequence):
        return []
    rows: list[dict[str, Any]] = []
    for item in source:
        record = as_mapping(item)
        statistics = record.get("statistics") if isinstance(record.get("statistics"), dict) else {}
        rows.append(
            {
                "project_id": first(record, "project_id", "id"),
                "project_name": first(record, "project_name", "name", "path_with_namespace"),
                "namespace": first(
                    record,
                    "namespace_name",
                    "namespace",
                    default=nested(record, "namespace", "full_path"),
                ),
                "visibility": record.get("visibility", ""),
                "created_at": record.get("created_at", ""),
                "last_activity_at": record.get("last_activity_at", ""),
                "repository_size_mb": first(
                    record,
                    "repository_size_mb",
                    default=statistics.get(
                        "repository_size_mb", statistics.get("repository_size", "")
                    ),
                ),
                "storage_size_mb": first(
                    record,
                    "storage_size_mb",
                    "total_storage_mb",
                    default=statistics.get("storage_size_mb", statistics.get("storage_size", "")),
                ),
                "artifact_size_mb": first(
                    record,
                    "artifact_size_mb",
                    default=statistics.get(
                        "artifact_size_mb", statistics.get("job_artifacts_size", "")
                    ),
                ),
                "branch_count": record.get("branch_count", ""),
                "tag_count": record.get("tag_count", ""),
                "commit_count": record.get("commit_count", ""),
                "pipeline_count": record.get("pipeline_count", ""),
                "pipeline_success_rate": record.get("pipeline_success_rate", ""),
                "has_ci": record.get("has_ci", False),
                "open_merge_requests": first(
                    record,
                    "open_merge_request_count",
                    "open_merge_requests",
                    "merge_request_count",
                ),
                "open_issues": first(record, "open_issue_count", "open_issues", "issue_count"),
                "inactive": record.get("inactive", False),
                "days_inactive": record.get("days_inactive", ""),
                "cleanup_score": record.get("cleanup_score", ""),
                "cleanup_priority": record.get("cleanup_priority", "None"),
                "recent_commit_count": record.get("recent_commit_count", 0),
            }
        )
    return rows


def _pipeline_rows(analysis: Mapping[str, Any]) -> list[dict[str, Any]]:
    source = analysis.get("pipeline_trends") or []
    if not isinstance(source, Sequence):
        return []
    rows: list[dict[str, Any]] = []
    for item in source:
        record = as_mapping(item)
        rows.append(
            {
                "date": record.get("date", ""),
                "pipeline_count": record.get("pipeline_count", 0),
                "success_count": record.get("success_count", 0),
                "failed_count": record.get("failed_count", 0),
                "success_rate": record.get("success_rate", 0),
                "failure_rate": record.get("failure_rate", 0),
                "status_counts": record.get("status_counts", {}),
            }
        )
    return rows


def _cleanup_rows(analysis: Mapping[str, Any]) -> list[dict[str, Any]]:
    source = analysis.get("cleanup_candidates", [])
    if not isinstance(source, Sequence):
        return []
    rows: list[dict[str, Any]] = []
    for item in source:
        record = as_mapping(item)
        rows.append(
            {
                "candidate_type": first(record, "candidate_type", "type", "category"),
                "project_id": record.get("project_id", ""),
                "project_name": first(record, "project_name", "name"),
                "namespace": record.get("namespace", ""),
                "risk": first(record, "risk", "risk_level"),
                "cleanup_score": first(record, "cleanup_score", "score"),
                "estimated_reclaim_mb": first(
                    record, "estimated_reclaim_mb", "storage_cleanup_potential_mb"
                ),
                "reason": first(record, "reason", "reasons"),
                "recommendation": record.get("recommendation", "Manual review required"),
                "requires_approval": True,
            }
        )
    return rows


def export_tableau_workbooks(output_dir: str | Path, analysis: Mapping[str, Any]) -> list[Path]:
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    return [
        write_csv(
            destination / "tableau_project_usage.csv",
            _project_rows(analysis),
            fieldnames=PROJECT_FIELDS,
        ),
        write_csv(
            destination / "tableau_pipeline_trends.csv",
            _pipeline_rows(analysis),
            fieldnames=PIPELINE_FIELDS,
        ),
        write_csv(
            destination / "tableau_cleanup_candidates.csv",
            _cleanup_rows(analysis),
            fieldnames=CLEANUP_FIELDS,
        ),
    ]
