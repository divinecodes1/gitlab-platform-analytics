"""CI/CD adoption, reliability, activity, and trend metrics."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import mean
from typing import Any, Iterable, Mapping

from src.models import (
    Pipeline,
    Project,
    as_pipeline,
    as_project,
    days_since,
    isoformat_utc,
    latest_datetime,
    parse_datetime,
    utc_now,
)


ProjectInput = Project | Mapping[str, Any]
PipelineInput = Pipeline | Mapping[str, Any]
SUCCESS_STATUSES = {"success"}
FAILURE_STATUSES = {"failed"}
TERMINAL_STATUSES = {"success", "failed", "canceled", "skipped"}


def _project_key(value: int | str | None) -> str:
    return "" if value is None else str(value)


def _percent(numerator: int | float, denominator: int | float) -> float:
    return round((float(numerator) / float(denominator) * 100), 2) if denominator else 0.0


def calculate_pipeline_success_rate(pipelines: Iterable[PipelineInput]) -> float:
    items = [as_pipeline(pipeline) for pipeline in pipelines]
    return _percent(sum(pipeline.status in SUCCESS_STATUSES for pipeline in items), len(items))


def calculate_pipeline_failure_rate(pipelines: Iterable[PipelineInput]) -> float:
    items = [as_pipeline(pipeline) for pipeline in pipelines]
    return _percent(sum(pipeline.status in FAILURE_STATUSES for pipeline in items), len(items))


# Concise aliases are convenient for notebooks and preserve an obvious API.
calculate_success_rate = calculate_pipeline_success_rate
calculate_failure_rate = calculate_pipeline_failure_rate


class CICDUsageAnalyzer:
    def __init__(
        self,
        activity_window_days: int = 30,
        stale_pipeline_days: int = 90,
        *,
        recent_days: int | None = None,
    ) -> None:
        if recent_days is not None:
            activity_window_days = recent_days
        if activity_window_days < 1 or stale_pipeline_days < 1:
            raise ValueError("CI/CD analysis windows must be at least one day")
        self.activity_window_days = int(activity_window_days)
        self.stale_pipeline_days = int(stale_pipeline_days)

    def analyze_project(
        self,
        project: ProjectInput,
        pipelines: Iterable[PipelineInput] = (),
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        item = as_project(project)
        pipeline_items = [as_pipeline(value) for value in pipelines]
        reference = parse_datetime(now) if now is not None else utc_now()
        assert reference is not None
        recent_cutoff = reference - timedelta(days=self.activity_window_days)

        statuses = Counter(pipeline.status or "unknown" for pipeline in pipeline_items)
        observed_count = len(pipeline_items)
        pipeline_count = observed_count or item.pipeline_count
        failed_count = statuses["failed"] if observed_count else item.failed_pipeline_count
        success_count = statuses["success"]
        if not observed_count and pipeline_count:
            # Summary-only fixtures often include counts but omit every pipeline.
            success_count = max(0, pipeline_count - failed_count)

        latest_pipeline = latest_datetime(
            [item.last_pipeline_at, *(pipeline.activity_at for pipeline in pipeline_items)]
        )
        last_pipeline_age = days_since(latest_pipeline, now=reference)
        recent_count = sum(
            pipeline.activity_at is not None and pipeline.activity_at >= recent_cutoff
            for pipeline in pipeline_items
        )
        has_ci = bool(
            pipeline_count
            or item.last_pipeline_status
            or latest_pipeline is not None
        )
        stale_ci = bool(
            has_ci
            and last_pipeline_age is not None
            and last_pipeline_age >= self.stale_pipeline_days
        )
        durations = [
            pipeline.duration
            for pipeline in pipeline_items
            if pipeline.duration is not None and pipeline.duration >= 0
        ]
        denominator = pipeline_count
        return {
            "project_id": item.id,
            "project_name": item.name,
            "path_with_namespace": item.path_with_namespace,
            "namespace": item.namespace,
            "has_ci": has_ci,
            "pipeline_count": pipeline_count,
            "observed_pipeline_count": observed_count,
            "success_count": success_count,
            "failed_count": failed_count,
            "pipeline_success_rate": _percent(success_count, denominator),
            "pipeline_failure_rate": _percent(failed_count, denominator),
            "pipeline_runs_last_30_days": recent_count
            if self.activity_window_days == 30
            else None,
            "pipeline_runs_in_window": recent_count,
            "activity_window_days": self.activity_window_days,
            "last_pipeline_at": isoformat_utc(latest_pipeline),
            "last_pipeline_age_days": last_pipeline_age,
            "last_pipeline_status": (
                max(
                    pipeline_items,
                    key=lambda pipeline: pipeline.activity_at
                    or datetime.min.replace(tzinfo=reference.tzinfo),
                ).status
                if pipeline_items
                else item.last_pipeline_status
            ),
            "stale_ci": stale_ci,
            "status_counts": dict(sorted(statuses.items())),
            "average_pipeline_duration_seconds": (
                round(mean(durations), 2) if durations else None
            ),
            "recommendation": (
                "Add a GitLab CI pipeline"
                if not has_ci
                else "Review whether CI configuration is still maintained"
                if stale_ci
                else "Investigate recurring pipeline failures"
                if failed_count > success_count and pipeline_count > 0
                else "No CI/CD adoption action required"
            ),
        }

    def projects_without_pipelines(
        self,
        projects: Iterable[ProjectInput],
        pipelines: Iterable[PipelineInput] = (),
    ) -> list[dict[str, Any]]:
        project_items = [as_project(project) for project in projects]
        by_project: dict[str, list[Pipeline]] = defaultdict(list)
        for pipeline_input in pipelines:
            pipeline = as_pipeline(pipeline_input)
            by_project[_project_key(pipeline.project_id)].append(pipeline)
        findings = [
            self.analyze_project(
                project, by_project.get(_project_key(project.id), ())
            )
            for project in project_items
        ]
        return [finding for finding in findings if not finding["has_ci"]]

    def analyze(
        self,
        projects: Iterable[ProjectInput],
        pipelines: Iterable[PipelineInput] = (),
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        project_items = [as_project(project) for project in projects]
        pipeline_items = [as_pipeline(pipeline) for pipeline in pipelines]
        reference = parse_datetime(now) if now is not None else utc_now()
        assert reference is not None

        by_project: dict[str, list[Pipeline]] = defaultdict(list)
        for pipeline in pipeline_items:
            by_project[_project_key(pipeline.project_id)].append(pipeline)
        project_metrics = [
            self.analyze_project(
                project,
                by_project.get(_project_key(project.id), ()),
                now=reference,
            )
            for project in project_items
        ]

        status_counts = Counter(pipeline.status or "unknown" for pipeline in pipeline_items)
        observed_total = len(pipeline_items)
        if observed_total:
            total_count = observed_total
            success_count = status_counts["success"]
            failed_count = status_counts["failed"]
        else:
            total_count = sum(metric["pipeline_count"] for metric in project_metrics)
            success_count = sum(metric["success_count"] for metric in project_metrics)
            failed_count = sum(metric["failed_count"] for metric in project_metrics)

        completed_count = success_count + failed_count
        projects_with_ci = [metric for metric in project_metrics if metric["has_ci"]]
        projects_without_ci = [metric for metric in project_metrics if not metric["has_ci"]]
        stale_projects = [metric for metric in project_metrics if metric["stale_ci"]]

        daily: dict[str, Counter[str]] = defaultdict(Counter)
        for pipeline in pipeline_items:
            timestamp = pipeline.created_at or pipeline.activity_at
            if timestamp is None:
                continue
            key = timestamp.date().isoformat()
            daily[key]["total"] += 1
            daily[key][pipeline.status or "unknown"] += 1
        trends: list[dict[str, Any]] = []
        for day, counts in sorted(daily.items()):
            total = counts["total"]
            trends.append(
                {
                    "date": day,
                    "pipeline_count": total,
                    "success_count": counts["success"],
                    "failed_count": counts["failed"],
                    "success_rate": _percent(counts["success"], total),
                    "failure_rate": _percent(counts["failed"], total),
                    "status_counts": {
                        key: value for key, value in sorted(counts.items()) if key != "total"
                    },
                }
            )

        durations = [
            pipeline.duration
            for pipeline in pipeline_items
            if pipeline.duration is not None and pipeline.duration >= 0
        ]
        most_active = sorted(
            project_metrics,
            key=lambda metric: (
                -metric["pipeline_runs_in_window"],
                -metric["pipeline_count"],
                metric["path_with_namespace"],
            ),
        )
        return {
            "generated_at": isoformat_utc(reference),
            "total_projects": len(project_items),
            "projects_with_ci_count": len(projects_with_ci),
            "projects_without_ci_count": len(projects_without_ci),
            "ci_cd_adoption_rate": _percent(len(projects_with_ci), len(project_items)),
            "total_pipeline_count": total_count,
            "observed_pipeline_count": observed_total,
            "successful_pipeline_count": success_count,
            "failed_pipeline_count": failed_count,
            "pipeline_success_rate": _percent(success_count, total_count),
            "pipeline_failure_rate": _percent(failed_count, total_count),
            "completed_pipeline_success_rate": _percent(success_count, completed_count),
            "completed_pipeline_failure_rate": _percent(failed_count, completed_count),
            "pipeline_runs_last_30_days": sum(
                metric["pipeline_runs_in_window"] for metric in project_metrics
            )
            if self.activity_window_days == 30
            else None,
            "pipeline_runs_in_window": sum(
                metric["pipeline_runs_in_window"] for metric in project_metrics
            ),
            "activity_window_days": self.activity_window_days,
            "stale_ci_project_count": len(stale_projects),
            "average_pipeline_duration_seconds": (
                round(mean(durations), 2) if durations else None
            ),
            "status_counts": dict(sorted(status_counts.items())),
            "projects_without_ci": projects_without_ci,
            "stale_ci_projects": stale_projects,
            "most_active_projects": most_active[:10],
            "projects": project_metrics,
            "pipeline_trends": trends,
        }

    analyze_usage = analyze
    analyze_cicd_usage = analyze


CICDAnalyzer = CICDUsageAnalyzer


def analyze_cicd_usage(
    projects: Iterable[ProjectInput],
    pipelines: Iterable[PipelineInput] = (),
    *,
    now: datetime | str | None = None,
    activity_window_days: int = 30,
    stale_pipeline_days: int = 90,
) -> dict[str, Any]:
    return CICDUsageAnalyzer(
        activity_window_days=activity_window_days,
        stale_pipeline_days=stale_pipeline_days,
    ).analyze(projects, pipelines, now=now)


__all__ = [
    "CICDAnalyzer",
    "CICDUsageAnalyzer",
    "calculate_failure_rate",
    "calculate_pipeline_failure_rate",
    "calculate_pipeline_success_rate",
    "calculate_success_rate",
    "analyze_cicd_usage",
]
