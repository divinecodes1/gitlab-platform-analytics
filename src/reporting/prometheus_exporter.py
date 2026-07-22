"""Render aggregate KPIs in Prometheus text exposition format."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

METRICS: dict[str, tuple[str, str]] = {
    "total_projects": ("gitlab_analytics_projects_total", "GitLab projects analyzed"),
    "inactive_projects": ("gitlab_analytics_inactive_projects", "Inactive project candidates"),
    "duplicate_candidates": (
        "gitlab_analytics_duplicate_candidates",
        "Possible duplicate repository candidates",
    ),
    "large_repositories": (
        "gitlab_analytics_large_repositories",
        "Repositories above the configured size threshold",
    ),
    "stale_artifacts": ("gitlab_analytics_stale_artifacts", "Stale artifact candidates"),
    "projects_without_ci": (
        "gitlab_analytics_projects_without_ci",
        "Projects without detected CI/CD pipelines",
    ),
    "pipeline_success_rate": (
        "gitlab_analytics_pipeline_success_ratio",
        "Successful pipelines divided by all observed pipelines",
    ),
    "storage_cleanup_potential_mb": (
        "gitlab_analytics_cleanup_potential_bytes",
        "Estimated bytes reclaimable after approval",
    ),
    "cleanup_candidates": ("gitlab_analytics_cleanup_candidates", "All cleanup review candidates"),
    "ci_cd_adoption_rate": (
        "gitlab_analytics_ci_adoption_ratio",
        "Projects with detected CI/CD divided by projects analyzed",
    ),
    "large_artifacts": (
        "gitlab_analytics_large_artifacts",
        "Artifacts above the configured large-artifact threshold",
    ),
    "artifact_retention_issues": (
        "gitlab_analytics_artifact_retention_issues",
        "Artifacts with missing or expired retention configuration",
    ),
    "total_repository_size_mb": (
        "gitlab_analytics_repository_storage_bytes",
        "Repository storage observed in bytes",
    ),
    "total_storage_size_mb": (
        "gitlab_analytics_total_storage_bytes",
        "Total GitLab project storage observed in bytes",
    ),
    "artifact_storage_mb": (
        "gitlab_analytics_artifact_storage_bytes",
        "Artifact storage observed in bytes",
    ),
    "recent_commits": (
        "gitlab_analytics_recent_commits",
        "Commit records observed in the configured lookback window",
    ),
    "active_developers_recent_window": (
        "gitlab_analytics_active_developers",
        "Distinct commit authors observed in the configured lookback window",
    ),
}

PERCENT_KEYS = {"pipeline_success_rate", "ci_cd_adoption_rate"}
MEGABYTE_KEYS = {
    "storage_cleanup_potential_mb",
    "total_repository_size_mb",
    "total_storage_size_mb",
    "artifact_storage_mb",
}


def _numeric(value: Any) -> float:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _label(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render_prometheus_metrics(
    kpis: Mapping[str, Any], analysis: Mapping[str, Any] | None = None
) -> str:
    lines: list[str] = []
    for source_name, (metric_name, help_text) in METRICS.items():
        value = _numeric(kpis.get(source_name, 0))
        if source_name in PERCENT_KEYS and value > 1:
            value /= 100
        if source_name in MEGABYTE_KEYS:
            value *= 1024 * 1024
        lines.extend(
            [
                f"# HELP {metric_name} {help_text}",
                f"# TYPE {metric_name} gauge",
                f'{metric_name}{{source="gitlab-platform-analytics"}} {value:g}',
            ]
        )
    if analysis:
        age_buckets = analysis.get("inactive_project_age_buckets", {})
        if isinstance(age_buckets, Mapping):
            lines.extend(
                [
                    "# HELP gitlab_analytics_inactive_age_bucket Projects grouped by inactivity age",
                    "# TYPE gitlab_analytics_inactive_age_bucket gauge",
                ]
            )
            for bucket, count in age_buckets.items():
                lines.append(
                    f'gitlab_analytics_inactive_age_bucket{{bucket="{_label(bucket)}"}} {_numeric(count):g}'
                )

        namespace_rows = analysis.get("storage_by_namespace", [])
        if isinstance(namespace_rows, list):
            lines.extend(
                [
                    "# HELP gitlab_analytics_namespace_storage_bytes Total storage by GitLab namespace",
                    "# TYPE gitlab_analytics_namespace_storage_bytes gauge",
                    "# HELP gitlab_analytics_namespace_cleanup_potential_bytes Estimated approved cleanup potential by namespace",
                    "# TYPE gitlab_analytics_namespace_cleanup_potential_bytes gauge",
                ]
            )
            for row in namespace_rows:
                if not isinstance(row, Mapping):
                    continue
                namespace = _label(row.get("namespace", "(unknown)"))
                storage = _numeric(row.get("storage_size_bytes", 0))
                cleanup = _numeric(row.get("storage_cleanup_potential_bytes", 0))
                lines.append(
                    f'gitlab_analytics_namespace_storage_bytes{{namespace="{namespace}"}} {storage:g}'
                )
                lines.append(
                    f'gitlab_analytics_namespace_cleanup_potential_bytes{{namespace="{namespace}"}} {cleanup:g}'
                )
    lines.append("")
    return "\n".join(lines)
