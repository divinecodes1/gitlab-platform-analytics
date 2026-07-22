"""Repository storage and CI/CD artifact cleanup analytics."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from src.models import (
    Artifact,
    Project,
    as_artifact,
    as_project,
    days_since,
    isoformat_utc,
    parse_datetime,
    utc_now,
)

MEBIBYTE = 1024**2
GIBIBYTE = 1024**3
ProjectInput = Project | Mapping[str, Any]
ArtifactInput = Artifact | Mapping[str, Any]


def bytes_to_mb(value: int | float) -> float:
    return round(max(0.0, float(value)) / MEBIBYTE, 2)


def bytes_to_gb(value: int | float) -> float:
    return round(max(0.0, float(value)) / GIBIBYTE, 3)


def _project_key(value: int | str | None) -> str:
    return "" if value is None else str(value)


class StorageAnalyzer:
    def __init__(
        self,
        large_repository_threshold_mb: float = 500,
        stale_artifact_days: int = 90,
        *,
        large_repo_threshold_mb: float | None = None,
        large_storage_threshold_mb: float | None = None,
        large_artifact_threshold_mb: float = 100,
        excessive_artifact_storage_mb: float = 500,
        artifact_stale_days: int | None = None,
    ) -> None:
        if large_repo_threshold_mb is not None:
            large_repository_threshold_mb = large_repo_threshold_mb
        if artifact_stale_days is not None:
            stale_artifact_days = artifact_stale_days
        if large_repository_threshold_mb < 0:
            raise ValueError("large repository threshold cannot be negative")
        if large_storage_threshold_mb is not None and large_storage_threshold_mb < 0:
            raise ValueError("large storage threshold cannot be negative")
        if large_artifact_threshold_mb < 0 or excessive_artifact_storage_mb < 0:
            raise ValueError("artifact storage thresholds cannot be negative")
        if stale_artifact_days < 0:
            raise ValueError("stale_artifact_days cannot be negative")
        self.large_repository_threshold_bytes = int(large_repository_threshold_mb * MEBIBYTE)
        self.large_storage_threshold_bytes = int(
            (
                large_storage_threshold_mb
                if large_storage_threshold_mb is not None
                else large_repository_threshold_mb
            )
            * MEBIBYTE
        )
        self.stale_artifact_days = int(stale_artifact_days)
        self.large_artifact_threshold_bytes = int(large_artifact_threshold_mb * MEBIBYTE)
        self.excessive_artifact_storage_bytes = int(excessive_artifact_storage_mb * MEBIBYTE)

    def assess_project(self, project: ProjectInput) -> dict[str, Any]:
        item = as_project(project)
        calculated = item.repository_size + item.artifacts_size
        total_storage = item.storage_size or calculated
        is_large_repository = item.repository_size >= self.large_repository_threshold_bytes
        is_large_storage = total_storage >= self.large_storage_threshold_bytes
        is_artifact_heavy = item.artifacts_size >= self.excessive_artifact_storage_bytes
        return {
            "project_id": item.id,
            "project_name": item.name,
            "path_with_namespace": item.path_with_namespace,
            "namespace": item.namespace,
            "repository_size_bytes": item.repository_size,
            "repository_size_mb": bytes_to_mb(item.repository_size),
            "storage_size_bytes": total_storage,
            "storage_size_mb": bytes_to_mb(total_storage),
            "artifact_size_bytes": item.artifacts_size,
            "artifact_size_mb": bytes_to_mb(item.artifacts_size),
            "artifact_count": 0,
            "observed_artifact_size_bytes": 0,
            "observed_artifact_size_mb": 0.0,
            "stale_artifact_count": 0,
            "storage_cleanup_potential_bytes": 0,
            "storage_cleanup_potential_mb": 0.0,
            "is_large_repository": is_large_repository,
            "is_large_storage_consumer": is_large_storage,
            "is_artifact_heavy": is_artifact_heavy,
            "recommendation": (
                "Review repository history, LFS objects, and artifact retention"
                if is_large_repository or is_large_storage or is_artifact_heavy
                else "No storage action required"
            ),
        }

    def analyze_projects(self, projects: Iterable[ProjectInput]) -> list[dict[str, Any]]:
        return [self.assess_project(project) for project in projects]

    def find_large_projects(self, projects: Iterable[ProjectInput]) -> list[dict[str, Any]]:
        findings = self.analyze_projects(projects)
        return sorted(
            (
                finding
                for finding in findings
                if finding["is_large_repository"] or finding["is_large_storage_consumer"]
            ),
            key=lambda finding: (-finding["storage_size_bytes"], str(finding["project_id"])),
        )

    def assess_artifact(
        self,
        artifact: ArtifactInput,
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        item = as_artifact(artifact)
        reference = parse_datetime(now) if now is not None else utc_now()
        assert reference is not None
        age = days_since(item.created_at, now=reference)
        expired = item.expire_at is not None and item.expire_at <= reference
        erased = item.erased_at is not None and item.erased_at <= reference
        old = age is not None and age >= self.stale_artifact_days
        stale = not erased and (expired or old)
        large = not erased and item.size >= self.large_artifact_threshold_bytes
        retention_issue = not erased and item.expire_at is None
        reasons: list[str] = []
        if expired:
            reasons.append("Artifact retention date has expired")
        if old:
            reasons.append(f"Artifact is {age} days old")
        if item.expire_at is None:
            reasons.append("No expiration date configured")
        if erased:
            reasons.append("Artifact was already erased")
        return {
            "artifact_id": item.id,
            "project_id": item.project_id,
            "pipeline_id": item.pipeline_id,
            "job_id": item.job_id,
            "name": item.name,
            "filename": item.filename,
            "size_bytes": item.size,
            "artifact_size_mb": bytes_to_mb(item.size),
            "created_at": isoformat_utc(item.created_at),
            "expire_at": isoformat_utc(item.expire_at),
            "age_days": age,
            "artifact_age_days": age,
            "expired": expired,
            "erased": erased,
            "stale": stale,
            "large": large,
            "is_large_artifact": large,
            "retention_policy_issue": retention_issue,
            "cleanup_potential_bytes": item.size if stale else 0,
            "storage_cleanup_potential_mb": bytes_to_mb(item.size if stale else 0),
            "reasons": reasons,
            "recommendation": (
                "Delete after owner/policy review"
                if stale
                else "Configure an explicit artifact expiration policy"
                if retention_issue
                else "Review retention because this is a large artifact"
                if large
                else "Retain"
            ),
        }

    def find_stale_artifacts(
        self,
        artifacts: Iterable[ArtifactInput],
        *,
        now: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        findings = [self.assess_artifact(artifact, now=now) for artifact in artifacts]
        return sorted(
            (finding for finding in findings if finding["stale"]),
            key=lambda finding: (
                -finding["cleanup_potential_bytes"],
                -(finding["artifact_age_days"] or -1),
            ),
        )

    get_stale_artifacts = find_stale_artifacts

    def analyze_artifacts(
        self,
        artifacts: Iterable[ArtifactInput],
        *,
        now: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        """Assess every artifact; use ``find_stale_artifacts`` to filter."""

        return [self.assess_artifact(artifact, now=now) for artifact in artifacts]

    def analyze(
        self,
        projects: Iterable[ProjectInput],
        artifacts: Iterable[ArtifactInput] = (),
        *,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        project_items = [as_project(project) for project in projects]
        artifact_items = [as_artifact(artifact) for artifact in artifacts]
        project_findings = self.analyze_projects(project_items)
        artifact_findings = self.analyze_artifacts(artifact_items, now=now)
        stale_artifacts = sorted(
            (finding for finding in artifact_findings if finding["stale"]),
            key=lambda finding: (
                -finding["cleanup_potential_bytes"],
                -(finding["artifact_age_days"] or -1),
            ),
        )
        large_artifacts = sorted(
            (finding for finding in artifact_findings if finding["is_large_artifact"]),
            key=lambda finding: -finding["size_bytes"],
        )
        retention_issues = [
            finding for finding in artifact_findings if finding["retention_policy_issue"]
        ]
        large_projects = [
            finding
            for finding in project_findings
            if finding["is_large_repository"] or finding["is_large_storage_consumer"]
        ]
        large_projects.sort(key=lambda finding: -finding["storage_size_bytes"])

        observed_artifact_size = sum(artifact.size for artifact in artifact_items)
        reported_artifact_size = sum(project.artifacts_size for project in project_items)
        artifact_size = reported_artifact_size or observed_artifact_size
        cleanup_potential = sum(
            int(finding["cleanup_potential_bytes"]) for finding in stale_artifacts
        )

        artifact_count_by_project: Counter[str] = Counter()
        observed_size_by_project: Counter[str] = Counter()
        stale_count_by_project: Counter[str] = Counter()
        cleanup_by_project: Counter[str] = Counter()
        for finding in artifact_findings:
            key = _project_key(finding["project_id"])
            artifact_count_by_project[key] += 1
            observed_size_by_project[key] += finding["size_bytes"]
            if finding["stale"]:
                stale_count_by_project[key] += 1
                cleanup_by_project[key] += finding["cleanup_potential_bytes"]
        for finding in project_findings:
            key = _project_key(finding["project_id"])
            observed = observed_size_by_project[key]
            finding["artifact_count"] = artifact_count_by_project[key]
            finding["observed_artifact_size_bytes"] = observed
            finding["observed_artifact_size_mb"] = bytes_to_mb(observed)
            finding["stale_artifact_count"] = stale_count_by_project[key]
            finding["storage_cleanup_potential_bytes"] = cleanup_by_project[key]
            finding["storage_cleanup_potential_mb"] = bytes_to_mb(cleanup_by_project[key])
            finding["is_artifact_heavy"] = bool(
                max(finding["artifact_size_bytes"], observed)
                >= self.excessive_artifact_storage_bytes
            )
        artifact_heavy_projects = sorted(
            (finding for finding in project_findings if finding["is_artifact_heavy"]),
            key=lambda finding: (
                -max(
                    finding["artifact_size_bytes"],
                    finding["observed_artifact_size_bytes"],
                )
            ),
        )

        by_namespace: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "project_count": 0,
                "repository_size_bytes": 0,
                "storage_size_bytes": 0,
                "artifact_size_bytes": 0,
            }
        )
        project_namespace: dict[str, str] = {}
        for project, finding in zip(project_items, project_findings, strict=True):
            namespace = project.namespace or "(root)"
            project_namespace[_project_key(project.id)] = namespace
            aggregate = by_namespace[namespace]
            aggregate["project_count"] += 1
            aggregate["repository_size_bytes"] += finding["repository_size_bytes"]
            aggregate["storage_size_bytes"] += finding["storage_size_bytes"]
            aggregate["artifact_size_bytes"] += finding["artifact_size_bytes"]

        stale_by_namespace: dict[str, int] = defaultdict(int)
        for finding in stale_artifacts:
            namespace = project_namespace.get(_project_key(finding["project_id"]), "(unknown)")
            stale_by_namespace[namespace] += finding["cleanup_potential_bytes"]

        namespace_rows: list[dict[str, Any]] = []
        for namespace, aggregate in by_namespace.items():
            cleanup = stale_by_namespace.get(namespace, 0)
            namespace_rows.append(
                {
                    "namespace": namespace,
                    **aggregate,
                    "repository_size_mb": bytes_to_mb(aggregate["repository_size_bytes"]),
                    "storage_size_mb": bytes_to_mb(aggregate["storage_size_bytes"]),
                    "artifact_size_mb": bytes_to_mb(aggregate["artifact_size_bytes"]),
                    "storage_cleanup_potential_bytes": cleanup,
                    "storage_cleanup_potential_mb": bytes_to_mb(cleanup),
                }
            )
        namespace_rows.sort(key=lambda row: (-row["storage_size_bytes"], row["namespace"]))

        total_repository = sum(project.repository_size for project in project_items)
        total_storage = sum(
            project.storage_size or project.repository_size + project.artifacts_size
            for project in project_items
        )
        return {
            "project_count": len(project_items),
            "artifact_count": len(artifact_items),
            "large_repository_count": len(large_projects),
            "large_artifact_count": len(large_artifacts),
            "artifact_heavy_project_count": len(artifact_heavy_projects),
            "artifact_retention_issue_count": len(retention_issues),
            "stale_artifact_count": len(stale_artifacts),
            "total_repository_size_bytes": total_repository,
            "total_repository_size_mb": bytes_to_mb(total_repository),
            "total_storage_size_bytes": total_storage,
            "total_storage_size_mb": bytes_to_mb(total_storage),
            "total_artifact_size_bytes": artifact_size,
            "total_artifact_size_mb": bytes_to_mb(artifact_size),
            "observed_artifact_size_bytes": observed_artifact_size,
            "reported_artifact_size_bytes": reported_artifact_size,
            "storage_cleanup_potential_bytes": cleanup_potential,
            "storage_cleanup_potential_mb": bytes_to_mb(cleanup_potential),
            "large_projects": large_projects,
            "large_artifacts": large_artifacts,
            "artifact_heavy_projects": artifact_heavy_projects,
            "artifact_retention_issues": retention_issues,
            "stale_artifacts": stale_artifacts,
            "artifact_assessments": artifact_findings,
            "projects": project_findings,
            "storage_by_namespace": namespace_rows,
        }

    analyze_storage = analyze


def analyze_storage(
    projects: Iterable[ProjectInput],
    artifacts: Iterable[ArtifactInput] = (),
    *,
    now: datetime | str | None = None,
    large_repository_threshold_mb: float = 500,
    stale_artifact_days: int = 90,
) -> dict[str, Any]:
    return StorageAnalyzer(
        large_repository_threshold_mb=large_repository_threshold_mb,
        stale_artifact_days=stale_artifact_days,
    ).analyze(projects, artifacts, now=now)


def detect_stale_artifacts(
    artifacts: Iterable[ArtifactInput],
    stale_artifact_days: int = 90,
    *,
    now: datetime | str | None = None,
) -> list[dict[str, Any]]:
    return StorageAnalyzer(stale_artifact_days=stale_artifact_days).find_stale_artifacts(
        artifacts, now=now
    )


__all__ = [
    "GIBIBYTE",
    "MEBIBYTE",
    "StorageAnalyzer",
    "analyze_storage",
    "bytes_to_gb",
    "bytes_to_mb",
    "detect_stale_artifacts",
]
