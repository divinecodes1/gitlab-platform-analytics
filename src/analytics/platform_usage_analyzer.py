"""Aggregate platform KPIs and rank cleanup opportunities."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from src.analytics.cicd_usage_analyzer import CICDUsageAnalyzer
from src.analytics.duplicate_repo_detector import DuplicateRepositoryDetector
from src.analytics.inactive_project_detector import InactiveProjectDetector
from src.analytics.storage_analyzer import MEBIBYTE, StorageAnalyzer, bytes_to_mb
from src.models import (
    Artifact,
    Branch,
    Pipeline,
    Project,
    as_artifact,
    as_branch,
    as_pipeline,
    as_project,
    isoformat_utc,
    parse_datetime,
    utc_now,
)

ProjectInput = Project | Mapping[str, Any]
PipelineInput = Pipeline | Mapping[str, Any]
ArtifactInput = Artifact | Mapping[str, Any]
BranchInput = Branch | Mapping[str, Any]


def _key(identifier: Any, path: str = "") -> str:
    return str(identifier) if identifier is not None else path


def _priority(score: int) -> str:
    if score >= 75:
        return "Critical"
    if score >= 55:
        return "High"
    if score >= 30:
        return "Medium"
    if score > 0:
        return "Low"
    return "None"


def cleanup_score_breakdown(
    finding: Mapping[str, Any] | None = None,
    *,
    days_inactive: int | None = None,
    inactive: bool | None = None,
    duplicate: bool = False,
    large_repository: bool = False,
    stale_artifact_bytes: int = 0,
    without_ci: bool = False,
    archived: bool = False,
) -> dict[str, int]:
    """Return the transparent weighted components of a 0-100 cleanup score.

    A mapping can be supplied for notebook/reporting convenience; explicit
    keyword arguments take precedence whenever they carry a non-default value.
    The score ranks *review* candidates and never authorizes automatic deletion.
    """

    if finding:
        if days_inactive is None:
            days_inactive = finding.get("days_inactive")  # type: ignore[assignment]
        if inactive is None:
            inactive = bool(finding.get("inactive", False))
        duplicate = duplicate or bool(finding.get("duplicate") or finding.get("is_duplicate"))
        large_repository = large_repository or bool(
            finding.get("large_repository")
            or finding.get("is_large_repository")
            or finding.get("is_large_storage_consumer")
        )
        stale_artifact_bytes = stale_artifact_bytes or int(
            finding.get("stale_artifact_bytes") or finding.get("cleanup_potential_bytes") or 0
        )
        without_ci = without_ci or bool(finding.get("without_ci") or finding.get("has_ci") is False)
        archived = archived or bool(finding.get("archived"))

    inactivity_points = 0
    if inactive is not False and days_inactive is not None:
        if days_inactive >= 365:
            inactivity_points = 40
        elif days_inactive >= 180:
            inactivity_points = 30
        elif days_inactive >= 90:
            inactivity_points = 20
    elif inactive:
        inactivity_points = 15

    stale_points = 0
    if stale_artifact_bytes > 0:
        stale_points = 8
        stale_points += min(7, int(stale_artifact_bytes / (250 * MEBIBYTE)))
    return {
        "inactivity": inactivity_points,
        "duplicate": 20 if duplicate else 0,
        "large_storage": 15 if large_repository else 0,
        "stale_artifacts": stale_points,
        "missing_ci": 10 if without_ci else 0,
        "archived": 10 if archived else 0,
    }


def calculate_cleanup_score(finding: Mapping[str, Any] | None = None, **signals: Any) -> int:
    return min(100, sum(cleanup_score_breakdown(finding, **signals).values()))


class PlatformUsageAnalyzer:
    """Compose all core analyzers into dashboard-ready platform results."""

    def __init__(
        self,
        *,
        inactivity_days: int = 90,
        duplicate_similarity_threshold: float = 0.78,
        large_repository_threshold_mb: float = 500,
        large_artifact_threshold_mb: float = 100,
        excessive_artifact_storage_mb: float = 500,
        stale_artifact_days: int = 90,
        ci_activity_window_days: int = 30,
        stale_pipeline_days: int = 90,
        duplicate_threshold: float | None = None,
        large_repository_mb: float | None = None,
    ) -> None:
        if duplicate_threshold is not None:
            duplicate_similarity_threshold = duplicate_threshold
        if large_repository_mb is not None:
            large_repository_threshold_mb = large_repository_mb
        self.inactive_detector = InactiveProjectDetector(inactivity_days)
        self.duplicate_detector = DuplicateRepositoryDetector(duplicate_similarity_threshold)
        self.storage_analyzer = StorageAnalyzer(
            large_repository_threshold_mb=large_repository_threshold_mb,
            stale_artifact_days=stale_artifact_days,
            large_artifact_threshold_mb=large_artifact_threshold_mb,
            excessive_artifact_storage_mb=excessive_artifact_storage_mb,
        )
        self.cicd_analyzer = CICDUsageAnalyzer(
            activity_window_days=ci_activity_window_days,
            stale_pipeline_days=stale_pipeline_days,
        )

    def analyze(
        self,
        projects: Iterable[ProjectInput],
        pipelines: Iterable[PipelineInput] = (),
        artifacts: Iterable[ArtifactInput] = (),
        branches: Iterable[BranchInput] = (),
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        project_items = [as_project(project) for project in projects]
        pipeline_items = [as_pipeline(pipeline) for pipeline in pipelines]
        artifact_items = [as_artifact(artifact) for artifact in artifacts]
        branch_items = [as_branch(branch) for branch in branches]
        reference = parse_datetime(now) if now is not None else utc_now()
        assert reference is not None

        inactivity = self.inactive_detector.assess(
            project_items,
            pipelines=pipeline_items,
            branches=branch_items,
            now=reference,
        )
        inactive_projects = [finding for finding in inactivity if finding["inactive"]]
        duplicates = self.duplicate_detector.detect(project_items)
        duplicate_groups = self.duplicate_detector.group_duplicates(matches=duplicates)
        storage = self.storage_analyzer.analyze(project_items, artifact_items, now=reference)
        cicd = self.cicd_analyzer.analyze(project_items, pipeline_items, now=reference)

        inactivity_by_project = {
            _key(finding["project_id"], finding["path_with_namespace"]): finding
            for finding in inactivity
        }
        duplicate_keys: set[str] = set()
        duplicate_pair_count: Counter[str] = Counter()
        for match in duplicates:
            for side in ("project_a", "project_b"):
                summary = match[side]
                project_key = _key(summary.get("id"), summary.get("path_with_namespace", ""))
                duplicate_keys.add(project_key)
                duplicate_pair_count[project_key] += 1
        large_by_project = {
            _key(finding["project_id"], finding["path_with_namespace"]): finding
            for finding in storage["projects"]
        }
        ci_by_project = {
            _key(finding["project_id"], finding["path_with_namespace"]): finding
            for finding in cicd["projects"]
        }
        stale_bytes_by_project: Counter[str] = Counter()
        stale_count_by_project: Counter[str] = Counter()
        for artifact in storage["stale_artifacts"]:
            project_key = _key(artifact["project_id"])
            stale_bytes_by_project[project_key] += artifact["cleanup_potential_bytes"]
            stale_count_by_project[project_key] += 1

        cleanup_candidates: list[dict[str, Any]] = []
        for project in project_items:
            project_key = _key(project.id, project.path_with_namespace)
            inactive_finding = inactivity_by_project[project_key]
            storage_finding = large_by_project[project_key]
            ci_finding = ci_by_project[project_key]
            stale_bytes = stale_bytes_by_project[project_key]
            is_duplicate = project_key in duplicate_keys
            is_large = bool(
                storage_finding["is_large_repository"]
                or storage_finding["is_large_storage_consumer"]
            )
            score_parts = cleanup_score_breakdown(
                days_inactive=inactive_finding["days_inactive"],
                inactive=inactive_finding["inactive"],
                duplicate=is_duplicate,
                large_repository=is_large,
                stale_artifact_bytes=stale_bytes,
                without_ci=not ci_finding["has_ci"],
                archived=project.archived,
            )
            score = min(100, sum(score_parts.values()))
            if score <= 0:
                continue
            reasons: list[str] = []
            recommendations: list[str] = []
            if inactive_finding["inactive"]:
                reasons.append(f"Inactive for {inactive_finding['days_inactive']} days")
                recommendations.append(inactive_finding["recommendation"])
            if is_duplicate:
                reasons.append(f"Appears in {duplicate_pair_count[project_key]} duplicate pair(s)")
                recommendations.append("Review for consolidation with similar repositories")
            if is_large:
                reasons.append(f"Consumes {storage_finding['storage_size_mb']} MB of storage")
                recommendations.append(storage_finding["recommendation"])
            if stale_bytes:
                reasons.append(f"Has {stale_count_by_project[project_key]} stale artifact(s)")
                recommendations.append("Delete stale artifacts after policy/owner review")
            if not ci_finding["has_ci"]:
                reasons.append("No CI/CD pipeline usage detected")
                recommendations.append(
                    "Add CI/CD or confirm the repository is no longer maintained"
                )
            if project.archived:
                reasons.append("Project is already archived")
                recommendations.append("Apply the archived-project retention policy")
            cleanup_candidates.append(
                {
                    "candidate_type": "project_cleanup_review",
                    "project_id": project.id,
                    "project_name": project.name,
                    "path_with_namespace": project.path_with_namespace,
                    "namespace": project.namespace,
                    "cleanup_score": score,
                    "cleanup_priority": _priority(score),
                    "score_breakdown": score_parts,
                    "days_inactive": inactive_finding["days_inactive"],
                    "duplicate_candidate": is_duplicate,
                    "large_repository": is_large,
                    "stale_artifact_count": stale_count_by_project[project_key],
                    "storage_cleanup_potential_bytes": stale_bytes,
                    "storage_cleanup_potential_mb": bytes_to_mb(stale_bytes),
                    "has_ci": ci_finding["has_ci"],
                    "open_merge_request_count": project.open_merge_request_count,
                    "open_issue_count": project.open_issue_count,
                    "requires_owner_approval": True,
                    "reasons": reasons,
                    "reason": "; ".join(reasons),
                    "recommendations": list(dict.fromkeys(recommendations)),
                    "recommendation": "; ".join(dict.fromkeys(recommendations)),
                }
            )
        cleanup_candidates.sort(
            key=lambda candidate: (
                -candidate["cleanup_score"],
                -candidate["storage_cleanup_potential_bytes"],
                candidate["path_with_namespace"],
            )
        )

        activity_trend = self._activity_trend(project_items, pipeline_items, branch_items)
        growth = self._project_growth(project_items)
        developer_activity = self._developer_activity(branch_items)
        most_active = sorted(
            cicd["projects"],
            key=lambda item: (
                -item["pipeline_runs_in_window"],
                item["last_pipeline_age_days"]
                if item["last_pipeline_age_days"] is not None
                else 10**9,
            ),
        )[:10]
        least_active = sorted(
            inactivity,
            key=lambda item: (
                -(item["days_inactive"] if item["days_inactive"] is not None else -1),
                item["path_with_namespace"],
            ),
        )[:10]

        inactive_age_buckets = {
            "90_to_179_days": sum(
                90 <= finding["days_inactive"] < 180
                for finding in inactive_projects
                if finding["days_inactive"] is not None
            ),
            "180_to_364_days": sum(
                180 <= finding["days_inactive"] < 365
                for finding in inactive_projects
                if finding["days_inactive"] is not None
            ),
            "365_plus_days": sum(
                finding["days_inactive"] >= 365
                for finding in inactive_projects
                if finding["days_inactive"] is not None
            ),
            "unknown": sum(finding["days_inactive"] is None for finding in inactive_projects),
        }

        kpis = {
            # Canonical short names are consumed by Prometheus/reporting; the
            # longer aliases make dashboard intent explicit.
            "total_projects": len(project_items),
            "total_projects_analyzed": len(project_items),
            "inactive_projects": len(inactive_projects),
            "duplicate_candidates": len(duplicate_keys),
            "duplicate_repository_candidates": len(duplicate_keys),
            "duplicate_repository_pairs": len(duplicates),
            "large_repositories": storage["large_repository_count"],
            "large_artifacts": storage["large_artifact_count"],
            "artifact_heavy_projects": storage["artifact_heavy_project_count"],
            "artifact_retention_issues": storage["artifact_retention_issue_count"],
            "stale_artifacts": storage["stale_artifact_count"],
            "projects_without_ci": cicd["projects_without_ci_count"],
            "ci_cd_adoption_rate": cicd["ci_cd_adoption_rate"],
            "pipeline_success_rate": cicd["pipeline_success_rate"],
            "pipeline_failure_rate": cicd["pipeline_failure_rate"],
            "total_repository_size_mb": storage["total_repository_size_mb"],
            "total_storage_size_mb": storage["total_storage_size_mb"],
            "artifact_storage_mb": storage["total_artifact_size_mb"],
            "storage_cleanup_potential_mb": storage["storage_cleanup_potential_mb"],
            "cleanup_opportunity_count": len(cleanup_candidates),
            "cleanup_candidates": len(cleanup_candidates),
        }
        return {
            "generated_at": isoformat_utc(reference),
            "kpis": kpis,
            "platform_kpis": kpis,
            "projects": [project.to_dict() for project in project_items],
            "pipelines": [pipeline.to_dict() for pipeline in pipeline_items],
            "artifacts": [artifact.to_dict() for artifact in artifact_items],
            "branches": [branch.to_dict() for branch in branch_items],
            "cleanup_candidates": cleanup_candidates,
            "inactive_projects": inactive_projects,
            "inactive_project_age_buckets": inactive_age_buckets,
            "duplicate_repositories": duplicates,
            "duplicate_candidates": duplicates,
            "duplicate_groups": duplicate_groups,
            "large_projects": storage["large_projects"],
            "large_repositories": storage["large_projects"],
            "large_artifacts": storage["large_artifacts"],
            "artifact_heavy_projects": storage["artifact_heavy_projects"],
            "artifact_retention_issues": storage["artifact_retention_issues"],
            "stale_artifacts": storage["stale_artifacts"],
            "storage": storage,
            "cicd": cicd,
            "most_active_repositories": most_active,
            "least_active_repositories": least_active,
            "repository_activity_trend": activity_trend,
            "project_growth_over_time": growth,
            "developer_activity_trends": developer_activity,
            "storage_by_namespace": storage["storage_by_namespace"],
        }

    analyze_platform_usage = analyze

    @staticmethod
    def _activity_trend(
        projects: Iterable[Project],
        pipelines: Iterable[Pipeline],
        branches: Iterable[Branch],
    ) -> list[dict[str, Any]]:
        months: dict[str, Counter[str]] = defaultdict(Counter)
        for project in projects:
            if project.last_activity_at:
                months[project.last_activity_at.strftime("%Y-%m")]["project_activity"] += 1
        for pipeline in pipelines:
            if timestamp := (pipeline.created_at or pipeline.activity_at):
                months[timestamp.strftime("%Y-%m")]["pipelines"] += 1
        for branch in branches:
            if branch.committed_at:
                months[branch.committed_at.strftime("%Y-%m")]["branch_commits"] += 1
        return [
            {
                "month": month,
                "project_activity_count": counts["project_activity"],
                "pipeline_count": counts["pipelines"],
                "branch_commit_count": counts["branch_commits"],
            }
            for month, counts in sorted(months.items())
        ]

    @staticmethod
    def _project_growth(projects: Iterable[Project]) -> list[dict[str, Any]]:
        created_by_month = Counter(
            project.created_at.strftime("%Y-%m")
            for project in projects
            if project.created_at is not None
        )
        cumulative = 0
        output: list[dict[str, Any]] = []
        for month, created_count in sorted(created_by_month.items()):
            cumulative += created_count
            output.append(
                {
                    "month": month,
                    "projects_created": created_count,
                    "cumulative_projects": cumulative,
                }
            )
        return output

    @staticmethod
    def _developer_activity(branches: Iterable[Branch]) -> list[dict[str, Any]]:
        activity: Counter[str] = Counter(
            branch.author_name for branch in branches if branch.author_name
        )
        return [
            {"developer": name, "latest_branch_commit_count": count}
            for name, count in activity.most_common()
        ]


PlatformAnalyzer = PlatformUsageAnalyzer


def analyze_platform_usage(
    projects: Iterable[ProjectInput],
    pipelines: Iterable[PipelineInput] = (),
    artifacts: Iterable[ArtifactInput] = (),
    branches: Iterable[BranchInput] = (),
    *,
    now: datetime | str | None = None,
    **analyzer_options: Any,
) -> dict[str, Any]:
    return PlatformUsageAnalyzer(**analyzer_options).analyze(
        projects, pipelines, artifacts, branches, now=now
    )


__all__ = [
    "PlatformAnalyzer",
    "PlatformUsageAnalyzer",
    "analyze_platform_usage",
    "calculate_cleanup_score",
    "cleanup_score_breakdown",
]
