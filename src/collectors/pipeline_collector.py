"""GitLab CI/CD pipeline collection."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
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


def normalize_pipeline(
    pipeline: Mapping[str, Any],
    *,
    project_id: str | int | None = None,
    project_path: str | None = None,
) -> JsonRecord:
    """Flatten a GitLab pipeline list/detail response."""

    if not isinstance(pipeline, Mapping):
        raise TypeError("pipeline must be a mapping")
    resolved_project_id = project_id
    if resolved_project_id is None:
        resolved_project_id = pipeline.get("project_id")
    pipeline_id = pipeline.get("id", pipeline.get("pipeline_id"))
    user = pipeline.get("user")
    if not isinstance(user, Mapping):
        user = {}
    commit = pipeline.get("commit")
    if not isinstance(commit, Mapping):
        commit = {}

    return {
        "id": pipeline_id,
        "pipeline_id": pipeline_id,
        "project_id": resolved_project_id,
        "project_path": project_path or pipeline.get("project_path"),
        "iid": pipeline.get("iid"),
        "name": pipeline.get("name"),
        "status": pipeline.get("status"),
        "source": pipeline.get("source"),
        "ref": pipeline.get("ref"),
        "sha": pipeline.get("sha"),
        "before_sha": pipeline.get("before_sha"),
        "tag": pipeline.get("tag"),
        "yaml_errors": pipeline.get("yaml_errors"),
        "created_at": pipeline.get("created_at"),
        "updated_at": pipeline.get("updated_at"),
        "started_at": pipeline.get("started_at"),
        "finished_at": pipeline.get("finished_at"),
        "committed_at": pipeline.get("committed_at", commit.get("committed_date")),
        "duration_seconds": pipeline.get("duration"),
        "queued_duration_seconds": pipeline.get("queued_duration"),
        "coverage": pipeline.get("coverage"),
        "web_url": pipeline.get("web_url"),
        "user_id": user.get("id"),
        "user_name": user.get("name"),
        "user_username": user.get("username"),
        "commit_title": commit.get("title"),
    }


class PipelineCollector:
    """Collect normalized pipelines for one or many projects."""

    def __init__(
        self,
        client: GitLabClient,
        output_path: str | Path | None = None,
    ) -> None:
        self.client = client
        self.output_path = Path(output_path) if output_path is not None else None

    def _persist(self, records: list[JsonRecord], save_to: str | Path | None) -> None:
        destination = Path(save_to) if save_to is not None else self.output_path
        if destination is not None:
            save_json(records, destination)

    def collect_project_pipelines(
        self,
        project: ProjectReference,
        *,
        status: str | None = None,
        updated_after: str | None = None,
        updated_before: str | None = None,
        ref: str | None = None,
        source: str | None = None,
        params: Mapping[str, Any] | None = None,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        project_id, project_path = project_context(project)
        query: dict[str, Any] = dict(params or {})
        for key, value in {
            "status": status,
            "updated_after": updated_after,
            "updated_before": updated_before,
            "ref": ref,
            "source": source,
        }.items():
            if value is not None:
                query[key] = value
        raw = self.client.get_project_pipelines(project_id, query)
        records = [
            normalize_pipeline(item, project_id=project_id, project_path=project_path)
            for item in raw
        ]
        self._persist(records, save_to)
        return records

    def collect_pipelines(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        *,
        status: str | None = None,
        updated_after: str | None = None,
        updated_before: str | None = None,
        ref: str | None = None,
        source: str | None = None,
        params: Mapping[str, Any] | None = None,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        records: list[JsonRecord] = []
        for project in project_references(projects):
            project_id, project_path = project_context(project)
            query: dict[str, Any] = dict(params or {})
            for key, value in {
                "status": status,
                "updated_after": updated_after,
                "updated_before": updated_before,
                "ref": ref,
                "source": source,
            }.items():
                if value is not None:
                    query[key] = value
            records.extend(
                normalize_pipeline(
                    item, project_id=project_id, project_path=project_path
                )
                for item in self.client.get_project_pipelines(project_id, query)
            )
        self._persist(records, save_to)
        return records

    def collect(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        **kwargs: Any,
    ) -> list[JsonRecord]:
        return self.collect_pipelines(projects, **kwargs)

    @staticmethod
    def normalize(
        pipeline: Mapping[str, Any],
        *,
        project_id: str | int | None = None,
        project_path: str | None = None,
    ) -> JsonRecord:
        return normalize_pipeline(
            pipeline, project_id=project_id, project_path=project_path
        )


__all__ = ["PipelineCollector", "normalize_pipeline"]
