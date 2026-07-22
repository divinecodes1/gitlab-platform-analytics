"""GitLab repository branch and commit collection."""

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


def normalize_commit(
    commit: Mapping[str, Any],
    *,
    project_id: str | int | None = None,
    project_path: str | None = None,
    branch_name: str | None = None,
) -> JsonRecord:
    """Normalize a GitLab commit response."""

    if not isinstance(commit, Mapping):
        raise TypeError("commit must be a mapping")
    commit_id = commit.get("id", commit.get("sha"))
    stats = commit.get("stats")
    if not isinstance(stats, Mapping):
        stats = {}
    signature = commit.get("signature")
    if not isinstance(signature, Mapping):
        signature = {}
    parent_ids = commit.get("parent_ids")
    if not isinstance(parent_ids, list):
        parent_ids = list(parent_ids) if isinstance(parent_ids, tuple) else []
    return {
        "id": commit_id,
        "commit_id": commit_id,
        "sha": commit_id,
        "short_id": commit.get("short_id"),
        "project_id": project_id if project_id is not None else commit.get("project_id"),
        "project_path": project_path or commit.get("project_path"),
        "branch_name": branch_name or commit.get("branch_name"),
        "title": commit.get("title"),
        "message": commit.get("message"),
        "author_name": commit.get("author_name"),
        "author_email": commit.get("author_email"),
        "authored_date": commit.get("authored_date"),
        "committer_name": commit.get("committer_name"),
        "committer_email": commit.get("committer_email"),
        "committed_date": commit.get("committed_date"),
        "created_at": commit.get("created_at", commit.get("committed_date")),
        "parent_ids": parent_ids,
        "web_url": commit.get("web_url"),
        "additions": stats.get("additions"),
        "deletions": stats.get("deletions"),
        "total_changes": stats.get("total"),
        "signature_type": signature.get("signature_type"),
        "verification_status": signature.get("verification_status"),
    }


def normalize_branch(
    branch: Mapping[str, Any],
    *,
    project_id: str | int | None = None,
    project_path: str | None = None,
) -> JsonRecord:
    """Normalize a branch and its embedded head commit."""

    if not isinstance(branch, Mapping):
        raise TypeError("branch must be a mapping")
    commit = branch.get("commit")
    if not isinstance(commit, Mapping):
        commit = {}
    branch_name = branch.get("name")
    resolved_project_id = (
        project_id if project_id is not None else branch.get("project_id")
    )
    head = normalize_commit(
        commit,
        project_id=resolved_project_id,
        project_path=project_path,
        branch_name=str(branch_name) if branch_name is not None else None,
    )
    return {
        "id": (
            f"{resolved_project_id}:{branch_name}"
            if resolved_project_id is not None
            else branch_name
        ),
        "project_id": resolved_project_id,
        "project_path": project_path or branch.get("project_path"),
        "name": branch_name,
        "branch_name": branch_name,
        "default": bool(branch.get("default", False)),
        "merged": bool(branch.get("merged", False)),
        "protected": bool(branch.get("protected", False)),
        "developers_can_push": branch.get("developers_can_push"),
        "developers_can_merge": branch.get("developers_can_merge"),
        "can_push": branch.get("can_push"),
        "web_url": branch.get("web_url"),
        "commit_id": head["commit_id"],
        "commit_short_id": head["short_id"],
        "commit_title": head["title"],
        "commit_message": head["message"],
        "commit_author_name": head["author_name"],
        "commit_author_email": head["author_email"],
        "commit_authored_date": head["authored_date"],
        "commit_committed_date": head["committed_date"],
        "last_commit_at": head["committed_date"] or head["created_at"],
    }


class BranchCollector:
    """Collect normalized branches and repository commits."""

    def __init__(
        self,
        client: GitLabClient,
        output_path: str | Path | None = None,
        *,
        commits_output_path: str | Path | None = None,
    ) -> None:
        self.client = client
        self.output_path = Path(output_path) if output_path is not None else None
        self.commits_output_path = (
            Path(commits_output_path) if commits_output_path is not None else None
        )

    @staticmethod
    def _save(
        records: list[JsonRecord],
        explicit: str | Path | None,
        default: Path | None,
    ) -> None:
        destination = Path(explicit) if explicit is not None else default
        if destination is not None:
            save_json(records, destination)

    def collect_branches(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        *,
        search: str | None = None,
        regex: str | None = None,
        params: Mapping[str, Any] | None = None,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        query: dict[str, Any] = dict(params or {})
        if search is not None:
            query["search"] = search
        if regex is not None:
            query["regex"] = regex
        records: list[JsonRecord] = []
        for project in project_references(projects):
            project_id, project_path = project_context(project)
            branches = self.client.get_project_branches(project_id, query)
            records.extend(
                normalize_branch(
                    branch, project_id=project_id, project_path=project_path
                )
                for branch in branches
            )
        self._save(records, save_to, self.output_path)
        return records

    def collect_project_branches(
        self, project: ProjectReference, **kwargs: Any
    ) -> list[JsonRecord]:
        return self.collect_branches(project, **kwargs)

    def collect_commits(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        *,
        ref_name: str | None = None,
        since: str | None = None,
        until: str | None = None,
        path: str | None = None,
        all_commits: bool | None = None,
        with_stats: bool = True,
        params: Mapping[str, Any] | None = None,
        save_to: str | Path | None = None,
    ) -> list[JsonRecord]:
        query: dict[str, Any] = dict(params or {})
        for key, value in {
            "ref_name": ref_name,
            "since": since,
            "until": until,
            "path": path,
            "all": all_commits,
            "with_stats": with_stats,
        }.items():
            if value is not None:
                query[key] = value
        records: list[JsonRecord] = []
        for project in project_references(projects):
            project_id, project_path = project_context(project)
            commits = self.client.get_project_commits(project_id, query)
            records.extend(
                normalize_commit(
                    commit, project_id=project_id, project_path=project_path
                )
                for commit in commits
            )
        self._save(records, save_to, self.commits_output_path)
        return records

    def collect_project_commits(
        self, project: ProjectReference, **kwargs: Any
    ) -> list[JsonRecord]:
        return self.collect_commits(project, **kwargs)

    def collect(
        self,
        projects: ProjectReference | Iterable[ProjectReference],
        **kwargs: Any,
    ) -> list[JsonRecord]:
        return self.collect_branches(projects, **kwargs)

    @staticmethod
    def normalize(
        branch: Mapping[str, Any],
        *,
        project_id: str | int | None = None,
        project_path: str | None = None,
    ) -> JsonRecord:
        return normalize_branch(
            branch, project_id=project_id, project_path=project_path
        )


__all__ = ["BranchCollector", "normalize_branch", "normalize_commit"]
