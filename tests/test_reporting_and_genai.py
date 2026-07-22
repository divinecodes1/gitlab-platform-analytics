from __future__ import annotations

import csv

from src.genai.recommendation_summarizer import deterministic_summary
from src.reporting.prometheus_exporter import render_prometheus_metrics
from src.reporting.tableau_exporter import export_tableau_workbooks


def test_deterministic_summary_is_evidence_grounded_and_requires_approval() -> None:
    summary = deterministic_summary(
        {
            "kpis": {
                "total_projects": 12,
                "inactive_projects": 3,
                "duplicate_candidates": 1,
                "stale_artifacts": 4,
                "projects_without_ci": 2,
                "pipeline_success_rate": 75,
                "storage_cleanup_potential_mb": 2048,
            }
        }
    )

    assert "Projects analyzed: 12" in summary
    assert "2.00 GB" in summary
    assert "human approval" in summary or "approval" in summary
    assert "archive or deletion" in summary


def test_prometheus_metrics_converts_percent_and_megabytes() -> None:
    output = render_prometheus_metrics(
        {"pipeline_success_rate": 80, "storage_cleanup_potential_mb": 2},
        {
            "inactive_project_age_buckets": {"365_plus_days": 3},
            "storage_by_namespace": [
                {
                    "namespace": "platform",
                    "storage_size_bytes": 1024,
                    "storage_cleanup_potential_bytes": 256,
                }
            ],
        },
    )

    assert "gitlab_analytics_pipeline_success_ratio" in output
    assert 'source="gitlab-platform-analytics"} 0.8' in output
    assert (
        'gitlab_analytics_cleanup_potential_bytes{source="gitlab-platform-analytics"} 2.09715e+06'
        in output
    )
    assert 'gitlab_analytics_inactive_age_bucket{bucket="365_plus_days"} 3' in output
    assert 'gitlab_analytics_namespace_storage_bytes{namespace="platform"} 1024' in output


def test_tableau_exports_have_stable_headers(tmp_path) -> None:
    paths = export_tableau_workbooks(
        tmp_path,
        {
            "projects": [
                {
                    "id": 7,
                    "name": "demo-service",
                    "namespace": {"full_path": "platform/demo"},
                    "statistics": {"repository_size": 1024},
                }
            ],
            "pipeline_trends": [
                {
                    "date": "2026-07-22",
                    "pipeline_count": 2,
                    "success_count": 1,
                    "failed_count": 1,
                    "success_rate": 50,
                    "failure_rate": 50,
                }
            ],
            "cleanup_candidates": [
                {
                    "candidate_type": "inactive_project",
                    "project_id": 7,
                    "project_name": "demo-service",
                    "reason": "No activity in 180 days",
                }
            ],
        },
    )

    assert len(paths) == 3
    with paths[0].open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["project_id"] == "7"
    assert rows[0]["project_name"] == "demo-service"
    assert "cleanup_score" in rows[0]
