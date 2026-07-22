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
        "Successful pipelines divided by terminal pipelines",
    ),
    "storage_cleanup_potential_mb": (
        "gitlab_analytics_cleanup_potential_bytes",
        "Estimated bytes reclaimable after approval",
    ),
    "cleanup_candidates": ("gitlab_analytics_cleanup_candidates", "All cleanup review candidates"),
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


def render_prometheus_metrics(kpis: Mapping[str, Any]) -> str:
    lines: list[str] = []
    for source_name, (metric_name, help_text) in METRICS.items():
        value = _numeric(kpis.get(source_name, 0))
        if source_name == "pipeline_success_rate" and value > 1:
            value /= 100
        if source_name == "storage_cleanup_potential_mb":
            value *= 1024 * 1024
        lines.extend(
            [
                f"# HELP {metric_name} {help_text}",
                f"# TYPE {metric_name} gauge",
                f'{metric_name}{{source="gitlab-platform-analytics"}} {value:g}',
            ]
        )
    lines.append("")
    return "\n".join(lines)
