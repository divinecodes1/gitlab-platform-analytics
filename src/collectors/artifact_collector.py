"""GitLab job and CI/CD artifact collection."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..gitlab_client import GitLabClient
from .gitlab_collector import (
    JsonRecord,
    ProjectReference,
    project_context,
    project_references,
    save_json,
)


def _pipeline_fields(job: Mapping[str, Any]) -> tuple[Any, Any, Any, Any]:
    pipeline = job.get("pipeline")
    if not isinstance(pipeline, Mapping):
        pipeline = {}
    return (
        pipeline.get("id", job.get("pipeline_id")),
        pipeline.get("status"),
        pipeline.get("ref", job.get("ref")),
        pipeline.get("sha", job.get("commit", {}).get("id") if isinstance(job.get("commit"), Mapping) else None),
    )


def _raw_artifacts(job: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Merge artifact representations without duplicating the archive."""

    value = job.get("artifacts")
    artifacts = [item for item in value if isinstance(item, Mapping)] if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else []
    artifact_file = job.get("artifacts_file")
    if isinstance(artifact_file, Mapping) and artifact_file:
        filename = artifact_file.get("filename")
        archive_present = any(
            item.get("file_type") == "archive"
            or (filename is not None and item.get("filename") == filename)
            for item in artifacts
        )
        if not archive_present and (filename or artifact_file.get("size") is not None):
            merged = dict(artifact_file)
            merged.setdefault("file_type", "archive")
            artifacts.append(merged)
    return artifacts


def normalize_job(
    job: Mapping[str, Any],
    *,
    project_id: str | int | None = None,
    project_path: str | None = None,
) -> JsonRecord:
    """Normalize a GitLab CI job and summarize all attached artifacts."""

    if not isinstance(job, Mapping):
        raise TypeError("job must be a mapping")
    pipeline_id, pipeline_status, pipeline_ref, pipeline_sha = _pipeline_fields(job)
    user = job.get("user")
    if not isinstance(user, Mapping):
        user = {}
    artifacts = _raw_artifacts(job)
    sizes = [item.get("size") for item in artifacts]
    artifact_size = sum(size for size in sizes if isinstance(size, (int, float)))
    runner = job.get("runner")
    if not isinstance(runner, Mapping):
        runner = {}

    return {
        "id": job.get("id", job.get("job_id")),
        "job_id": job.get("id", job.get("job_id")),
        "project_id": project_id if project_id is not None else job.get("project_id"),
        "project_path": project_path or job.get("project_path"),
        "pipeline_id": pipeline_id,
        "pipeline_status": pipeline_status,
        "name": job.get("name"),
        "stage": job.get("stage"),
        "status": job.get("status"),
        "failure_reason": job.get("failure_reason"),
        "ref": job.get("ref", pipeline_ref),
        "sha": job.get("commit", {}).get("id", pipeline_sha)
        if isinstance(job.get("commit"), Mapping)
        else pipeline_sha,
        "tag": job.get("tag"),
        "allow_failure": job.get("allow_failure"),
        "created_at": job.get("created_at"),
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
        "erased_at": job.get("erased_at"),
        "duration_seconds": job.get("duration"),
        "queued_duration_seconds": job.get("queued_duration"),
        "artifacts_expire_at": job.get("artifacts_expire_at"),
        "artifact_count": len(artifacts),
        "artifact_size": artifact_size,
        "artifact_size_bytes": artifact_size,
        "web_url": job.get("web_url"),
        "user_id": user.get("id"),
        "user_name": user.get("name"),
        "user_username": user.get("username"),
        "runner_id": runner.get("id"),
        "runner_description": runner.get("description"),
    }


def normalize_artifacts(
    job: Mapping[str, Any],
    *,
    project_id: str | int | None = None,
    project_path: str | None = None,
) -> list[JsonRecord]:
    """Flatten every artifact attached to a job into an analytics record."""

    return [
        normalize_artifact(
            artifact,
            job=job,
            index=index,
            project_id=project_id,
            project_path=project_path,
        )
        for index, artifact in enumerate(_raw_artifacts(job))
    ]


def normalize_artifact(
    artifact: Mapping[str, Any],
    *,
    job: Mapping[str, Any] | None = None,
    index: int = 0,
    project_id: str | int | None = None,
    project_path: str | None = None,
) -> JsonRecord:
    """Normalize one artifact, with optional parent-job context."""

    if not isinstance(artifact, Mapping):
        raise TypeError("artifact must be a mapping")
    job_context = job if job is not None else artifact
    normalized_job = normalize_job(
        job_context, project_id=project_id, project_path=project_path
    )
    file_type = artifact.get("file_type") or "archive"
    filename = artifact.get("filename")
    job_id = normalized_job["job_id"]
    job_url = normalized_job["web_url"]
    artifact_id = f"{job_id}:{file_type}:{index}:{filename or ''}".rstrip(":")
    return {
        "id": artifact_id,
        "artifact_id": artifact_id,
        "project_id": normalized_job["project_id"],
        "project_path": normalized_job["project_path"],
        "pipeline_id": normalized_job["pipeline_id"],
        "pipeline_status": normalized_job["pipeline_status"],
        "job_id": job_id,
        "job_name": normalized_job["name"],
        "job_stage": normalized_job["stage"],
        "job_status": normalized_job["status"],
        "ref": normalized_job["ref"],
        "sha": normalized_job["sha"],
        "filename": filename,
        "artifact_name": filename,
        "file_type": file_type,
        "file_format": artifact.get("file_format"),
        "size": artifact.get("size"),
        "artifact_size_bytes": artifact.get("size"),
        "created_at": normalized_job["created_at"],
        "finished_at": normalized_job["finished_at"],
        "expires_at": normalized_job["artifacts_expire_at"],
        "erased_at": normalized_job["erased_at"],
        "download_url": f"{str(job_url).rstrip('/')}/artifacts/download"
        if job_url
        else None,
        "job_web_url": job_url,
    }


class ArtifactCollector:
    """Collect jobs and flatten their artifact metadata."""

    def __init__(
        self,
        client: GitLabClient,
        output_path: str | Path | None = None,
        *,
        jobs_output_path: str | Path | None = None,
    ) -> None:
        self.client = client
        self.output_path = Path(output_path) if output_path is not None else None
        self.jobs_output_path = (
            Path(jobs_output_path) if jobs_output_path is not None else None
        )

    @staticmethod
    def _destination(
        explicit: str | Path | None, default: Path | None
    ) -> Path | None:
        return Path(explicit) if explicit is not None else default

    def _raw_jobs(
        self,
        project_id: str | int,
        pipeline_id: str | int | None,
        params: Mapping[str, Any],
    ) -> list[Any]:
        if pipeline_id is None:
            return self.client.get_project_jobs(project_id, params)
        return self.client.get_pipeline_jobs(project_id, pipeline_id, params)

    def collect_jobs(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        *,
        pipeline_id: str | int | None = None,
        scope: str | Iterable[str] | None = None,
        params: Mapping[str, Any] | None = None,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        query: dict[str, Any] = dict(params or {})
        if scope is not None:
            query["scope"] = scope
        records: list[JsonRecord] = []
        for project in project_references(projects):
            project_id, project_path = project_context(project)
            for job in self._raw_jobs(project_id, pipeline_id, query):
                records.append(
                    normalize_job(
                        job, project_id=project_id, project_path=project_path
                    )
                )
        destination = self._destination(save_to, self.jobs_output_path)
        if destination is not None:
            save_json(records, destination)
        return records

    def collect_artifacts(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        *,
        pipeline_id: str | int | None = None,
        scope: str | Iterable[str] | None = None,
        params: Mapping[str, Any] | None = None,
        include_jobs_without_artifacts: bool = False,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        query: dict[str, Any] = dict(params or {})
        if scope is not None:
            query["scope"] = scope
        records: list[JsonRecord] = []
        for project in project_references(projects):
            project_id, project_path = project_context(project)
            for job in self._raw_jobs(project_id, pipeline_id, query):
                artifacts = normalize_artifacts(
                    job, project_id=project_id, project_path=project_path
                )
                if artifacts:
                    records.extend(artifacts)
                elif include_jobs_without_artifacts:
                    normalized_job = normalize_job(
                        job, project_id=project_id, project_path=project_path
                    )
                    records.append(
                        {
                            "id": f"{normalized_job['job_id']}:none",
                            "artifact_id": None,
                            "project_id": normalized_job["project_id"],
                            "project_path": normalized_job["project_path"],
                            "pipeline_id": normalized_job["pipeline_id"],
                            "job_id": normalized_job["job_id"],
                            "job_name": normalized_job["name"],
                            "job_status": normalized_job["status"],
                            "artifact_size_bytes": 0,
                            "filename": None,
                            "file_type": None,
                            "expires_at": None,
                        }
                    )
        destination = self._destination(save_to, self.output_path)
        if destination is not None:
            save_json(records, destination)
        return records

    def collect_project_artifacts(
        self, project: ProjectReference, **kwargs: Any
    ) -> list[JsonRecord]:
        return self.collect_artifacts(project, **kwargs)

    def collect(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        **kwargs: Any,
    ) -> list[JsonRecord]:
        return self.collect_artifacts(projects, **kwargs)

    @staticmethod
    def normalize_job(
        job: Mapping[str, Any],
        *,
        project_id: str | int | None = None,
        project_path: str | None = None,
    ) -> JsonRecord:
        return normalize_job(job, project_id=project_id, project_path=project_path)

    @staticmethod
    def normalize(
        job: Mapping[str, Any],
        *,
        project_id: str | int | None = None,
        project_path: str | None = None,
    ) -> list[JsonRecord]:
        return normalize_artifacts(
            job, project_id=project_id, project_path=project_path
        )

    @staticmethod
    def normalize_artifact(
        artifact: Mapping[str, Any],
        *,
        job: Mapping[str, Any] | None = None,
        index: int = 0,
        project_id: str | int | None = None,
        project_path: str | None = None,
    ) -> JsonRecord:
        return normalize_artifact(
            artifact,
            job=job,
            index=index,
            project_id=project_id,
            project_path=project_path,
        )


__all__ = [
    "ArtifactCollector",
    "normalize_artifact",
    "normalize_artifacts",
    "normalize_job",
]
