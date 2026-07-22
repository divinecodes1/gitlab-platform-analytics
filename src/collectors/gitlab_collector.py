"""Project metadata collection and shared collector utilities."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, TypeAlias

from ..gitlab_client import GitLabClient

JsonRecord: TypeAlias = dict[str, Any]
ProjectReference: TypeAlias = str | int | Mapping[str, Any]


def save_json(data: Any, output_path: str | Path) -> Path:
    """Persist JSON atomically and return the resolved destination path."""

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(destination)
    return destination


def project_context(project: ProjectReference) -> tuple[str | int, str | None]:
    """Return ``(id, path)`` from an ID or a GitLab project dictionary."""

    if isinstance(project, Mapping):
        project_id = project.get("project_id", project.get("id"))
        if project_id is None:
            raise ValueError("project dictionaries must contain 'id' or 'project_id'")
        path = project.get("path_with_namespace") or project.get("name")
        return project_id, str(path) if path is not None else None
    if isinstance(project, (str, int)) and not isinstance(project, bool):
        if isinstance(project, str) and not project.strip():
            raise ValueError("project ID/path must not be empty")
        return project, None
    raise TypeError("project must be an ID, namespaced path, or mapping")


def project_references(
    projects: ProjectReference | Iterable[ProjectReference],
) -> list[ProjectReference]:
    if isinstance(projects, (str, int, Mapping)) and not isinstance(projects, bool):
        return [projects]
    return list(projects)


def _namespace_fields(project: Mapping[str, Any]) -> tuple[Any, str | None, str | None]:
    namespace = project.get("namespace")
    if isinstance(namespace, Mapping):
        namespace_id = namespace.get("id")
        namespace_name = (
            namespace.get("full_path") or namespace.get("path") or namespace.get("name")
        )
        namespace_kind = namespace.get("kind")
        return (
            namespace_id,
            str(namespace_name) if namespace_name is not None else None,
            (str(namespace_kind) if namespace_kind is not None else None),
        )
    return None, str(namespace) if namespace is not None else None, None


def _statistic(project: Mapping[str, Any], name: str) -> Any:
    statistics = project.get("statistics")
    if isinstance(statistics, Mapping) and name in statistics:
        return statistics[name]
    return project.get(name)


def normalize_project(project: Mapping[str, Any]) -> JsonRecord:
    """Flatten a GitLab project response into a stable analytics record."""

    if not isinstance(project, Mapping):
        raise TypeError("project must be a mapping")
    project_id = project.get("id", project.get("project_id"))
    namespace_id, namespace, namespace_kind = _namespace_fields(project)
    repository_size = _statistic(project, "repository_size")
    storage_size = _statistic(project, "storage_size")
    artifact_size = _statistic(project, "job_artifacts_size")
    last_pipeline = project.get("last_pipeline")
    if not isinstance(last_pipeline, Mapping):
        last_pipeline = {}

    record: JsonRecord = {
        "id": project_id,
        "project_id": project_id,
        "name": project.get("name"),
        "path": project.get("path"),
        "path_with_namespace": project.get("path_with_namespace"),
        "namespace_id": namespace_id,
        "namespace": namespace,
        "namespace_kind": namespace_kind,
        "description": project.get("description"),
        "repository_url": project.get("web_url") or project.get("http_url_to_repo"),
        "web_url": project.get("web_url"),
        "http_url_to_repo": project.get("http_url_to_repo"),
        "ssh_url_to_repo": project.get("ssh_url_to_repo"),
        "visibility": project.get("visibility"),
        "archived": bool(project.get("archived", False)),
        "created_at": project.get("created_at"),
        "last_activity_at": project.get("last_activity_at"),
        "default_branch": project.get("default_branch"),
        "topics": list(project.get("topics") or project.get("tag_list") or []),
        "repository_size": repository_size,
        "repository_size_bytes": repository_size,
        "storage_size": storage_size,
        "storage_size_bytes": storage_size,
        "artifact_size": artifact_size,
        "artifact_size_bytes": artifact_size,
        "lfs_objects_size_bytes": _statistic(project, "lfs_objects_size"),
        "packages_size_bytes": _statistic(project, "packages_size"),
        "wiki_size_bytes": _statistic(project, "wiki_size"),
        "snippets_size_bytes": _statistic(project, "snippets_size"),
        "uploads_size_bytes": _statistic(project, "uploads_size"),
        "container_registry_size_bytes": _statistic(project, "container_registry_size"),
        "open_issue_count": project.get("open_issues_count", project.get("issue_count")),
        "issue_count": project.get("open_issues_count", project.get("issue_count")),
        "merge_request_count": project.get(
            "open_merge_requests_count", project.get("merge_request_count")
        ),
        "star_count": project.get("star_count"),
        "fork_count": project.get("forks_count", project.get("fork_count")),
        "branch_count": project.get("branch_count"),
        "tag_count": project.get("tag_count"),
        "commit_count": project.get("commit_count"),
        "pipeline_count": project.get("pipeline_count"),
        "failed_pipeline_count": project.get("failed_pipeline_count"),
        "last_pipeline_status": project.get("last_pipeline_status", last_pipeline.get("status")),
        "last_pipeline_at": project.get("last_pipeline_at", last_pipeline.get("updated_at")),
        "empty_repo": project.get("empty_repo"),
        "readme_url": project.get("readme_url"),
    }
    return record


class GitLabCollector:
    """Collect and normalize GitLab project metadata."""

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

    def collect_projects(
        self,
        *,
        group_id: str | int | None = None,
        include_statistics: bool = True,
        include_subgroups: bool = True,
        membership: bool | None = None,
        owned: bool | None = None,
        archived: bool | None = None,
        params: Mapping[str, Any] | None = None,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        """Collect all visible projects, optionally scoped to a group."""

        query: dict[str, Any] = {
            "simple": False,
            "statistics": include_statistics,
            **dict(params or {}),
        }
        if membership is not None:
            query["membership"] = membership
        if owned is not None:
            query["owned"] = owned
        if archived is not None:
            query["archived"] = archived
        if group_id is None:
            endpoint = "projects"
        else:
            endpoint = f"groups/{self.client.encode_path_segment(group_id)}/projects"
            query.setdefault("include_subgroups", include_subgroups)

        raw_projects = self.client.get_all(endpoint, query)
        records = [normalize_project(project) for project in raw_projects]
        self._persist(records, save_to)
        return records

    def collect_project(
        self,
        project_id: str | int,
        *,
        save_to: str | Path | None = None,
    ) -> JsonRecord:
        raw = self.client.get_project(project_id)
        if not isinstance(raw, Mapping):
            raise TypeError("GitLab project response must be a mapping")
        record = normalize_project(raw)
        self._persist([record], save_to)
        return record

    def collect(self, **kwargs: Any) -> list[JsonRecord]:
        """Alias for :meth:`collect_projects`."""

        return self.collect_projects(**kwargs)

    @staticmethod
    def normalize(project: Mapping[str, Any]) -> JsonRecord:
        return normalize_project(project)

    @staticmethod
    def save(records: list[JsonRecord], output_path: str | Path) -> Path:
        return save_json(records, output_path)


ProjectCollector = GitLabCollector


__all__ = [
    "GitLabCollector",
    "JsonRecord",
    "ProjectCollector",
    "ProjectReference",
    "normalize_project",
    "project_context",
    "project_references",
    "save_json",
]
