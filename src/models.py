"""Domain models and date/serialization helpers for GitLab analytics.

The GitLab API is not completely consistent between endpoints: identifiers may
arrive as strings, some counters are absent unless ``statistics=true`` is used,
and timestamps can use either ``Z`` or explicit offsets.  The models in this
module deliberately accept those variations so the analytics layer can also be
used with exported/sample JSON while offline.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date, datetime, time, timezone
from typing import Any, Iterable, Mapping, TypeVar


UTC = timezone.utc
JsonMapping = Mapping[str, Any]


def parse_datetime(value: Any) -> datetime | None:
    """Parse a GitLab-style timestamp and return a UTC-aware ``datetime``.

    ``None`` and blank strings return ``None``.  Naive values are interpreted
    as UTC, which is useful for hand-written demo fixtures.  Numeric values are
    treated as Unix timestamps.
    """

    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = datetime.fromtimestamp(value, tz=UTC)
    elif isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        if candidate.endswith(("Z", "z")):
            candidate = candidate[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise ValueError(f"Invalid ISO-8601 datetime: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported datetime value: {type(value).__name__}")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def isoformat_utc(value: datetime | None) -> str | None:
    """Serialize a datetime in the compact UTC form used by GitLab."""

    parsed = parse_datetime(value)
    return parsed.isoformat().replace("+00:00", "Z") if parsed else None


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def days_since(value: Any, *, now: Any | None = None) -> int | None:
    """Return whole elapsed days, clamping future timestamps to zero."""

    parsed = parse_datetime(value)
    if parsed is None:
        return None
    reference = parse_datetime(now) if now is not None else utc_now()
    assert reference is not None
    return max(0, int((reference - parsed).total_seconds() // 86_400))


def latest_datetime(values: Iterable[Any]) -> datetime | None:
    parsed = [timestamp for value in values if (timestamp := parse_datetime(value))]
    return max(parsed) if parsed else None


def _nested(mapping: Mapping[str, Any], path: str, default: Any = None) -> Any:
    current: Any = mapping
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return default
        current = current[part]
    return current


def _first(mapping: Mapping[str, Any], *paths: str, default: Any = None) -> Any:
    for path in paths:
        value = _nested(mapping, path)
        if value is not None:
            return value
    return default


def _int(value: Any, default: int = 0) -> int:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value.lower() in {"true", "1", "yes", "on"}:
            return True
        if value.lower() in {"false", "0", "no", "off"}:
            return False
    return default if value is None else bool(value)


def _identifier(value: Any) -> int | str | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return str(value)


def _namespace_name(data: Mapping[str, Any]) -> str:
    namespace = data.get("namespace")
    if isinstance(namespace, Mapping):
        return str(
            namespace.get("full_path")
            or namespace.get("path")
            or namespace.get("name")
            or ""
        )
    if namespace:
        return str(namespace)
    path = str(data.get("path_with_namespace") or "")
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _json_value(value: Any, *, include_raw: bool) -> Any:
    if isinstance(value, datetime):
        return isoformat_utc(value)
    if isinstance(value, SerializableModel):
        return value.to_dict(include_raw=include_raw)
    if isinstance(value, Mapping):
        return {str(key): _json_value(item, include_raw=include_raw) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item, include_raw=include_raw) for item in value]
    return value


@dataclass(slots=True)
class SerializableModel:
    """Small mixin that makes dataclass instances JSON-ready."""

    def to_dict(self, *, include_raw: bool = False) -> dict[str, Any]:
        output: dict[str, Any] = {}
        for field in fields(self):
            if field.name == "raw" and not include_raw:
                continue
            output[field.name] = _json_value(
                getattr(self, field.name), include_raw=include_raw
            )
        return output


@dataclass(slots=True)
class Project(SerializableModel):
    id: int | str | None
    name: str
    path_with_namespace: str
    namespace: str = ""
    description: str = ""
    web_url: str = ""
    http_url_to_repo: str = ""
    ssh_url_to_repo: str = ""
    visibility: str = "private"
    created_at: datetime | None = None
    last_activity_at: datetime | None = None
    last_commit_at: datetime | None = None
    last_pipeline_at: datetime | None = None
    repository_size: int = 0
    storage_size: int = 0
    artifacts_size: int = 0
    branch_count: int = 0
    tag_count: int = 0
    commit_count: int = 0
    pipeline_count: int = 0
    last_pipeline_status: str = ""
    failed_pipeline_count: int = 0
    merge_request_count: int = 0
    open_merge_request_count: int = 0
    issue_count: int = 0
    open_issue_count: int = 0
    archived: bool = False
    empty_repo: bool = False
    default_branch: str = ""
    repository_files: tuple[str, ...] = ()
    raw: dict[str, Any] | None = None

    @property
    def key(self) -> int | str:
        return self.id if self.id is not None else self.path_with_namespace

    @property
    def repository_size_mb(self) -> float:
        return round(self.repository_size / (1024**2), 2)

    @property
    def storage_size_mb(self) -> float:
        return round(self.storage_size / (1024**2), 2)

    @classmethod
    def from_gitlab(cls, data: Mapping[str, Any]) -> "Project":
        if not isinstance(data, Mapping):
            raise TypeError("Project data must be a mapping")
        statistics = data.get("statistics")
        statistics = statistics if isinstance(statistics, Mapping) else {}
        last_pipeline = data.get("last_pipeline")
        last_pipeline = last_pipeline if isinstance(last_pipeline, Mapping) else {}
        repository_files = _first(
            data, "repository_files", "file_tree", "repository_structure", default=()
        )
        if isinstance(repository_files, str):
            repository_files = [repository_files]
        elif not isinstance(repository_files, Iterable) or isinstance(repository_files, Mapping):
            repository_files = []

        name = str(data.get("name") or data.get("path") or "")
        path = str(data.get("path_with_namespace") or data.get("full_path") or name)
        return cls(
            id=_identifier(data.get("id")),
            name=name,
            path_with_namespace=path,
            namespace=_namespace_name(data),
            description=str(data.get("description") or ""),
            web_url=str(data.get("web_url") or ""),
            http_url_to_repo=str(data.get("http_url_to_repo") or ""),
            ssh_url_to_repo=str(data.get("ssh_url_to_repo") or ""),
            visibility=str(data.get("visibility") or "private"),
            created_at=parse_datetime(data.get("created_at")),
            last_activity_at=parse_datetime(data.get("last_activity_at")),
            last_commit_at=parse_datetime(
                _first(data, "last_commit_at", "last_commit.committed_date", "commit.committed_date")
            ),
            last_pipeline_at=parse_datetime(
                _first(data, "last_pipeline_at", default=last_pipeline.get("updated_at") or last_pipeline.get("created_at"))
            ),
            repository_size=_int(
                _first(
                    data,
                    "repository_size",
                    "repository_size_bytes",
                    default=statistics.get("repository_size"),
                )
            ),
            storage_size=_int(
                _first(
                    data,
                    "storage_size",
                    "storage_size_bytes",
                    default=statistics.get("storage_size"),
                )
            ),
            artifacts_size=_int(
                _first(
                    data,
                    "artifacts_size",
                    "job_artifacts_size",
                    "artifact_size",
                    "artifact_size_bytes",
                    default=statistics.get("job_artifacts_size"),
                )
            ),
            branch_count=_int(data.get("branch_count")),
            tag_count=_int(data.get("tag_count")),
            commit_count=_int(data.get("commit_count")),
            pipeline_count=_int(data.get("pipeline_count")),
            last_pipeline_status=str(
                data.get("last_pipeline_status") or last_pipeline.get("status") or ""
            ).lower(),
            failed_pipeline_count=_int(data.get("failed_pipeline_count")),
            merge_request_count=_int(data.get("merge_request_count")),
            open_merge_request_count=_int(
                _first(
                    data,
                    "open_merge_request_count",
                    "open_merge_requests_count",
                    default=data.get("merge_request_count"),
                )
            ),
            issue_count=_int(data.get("issue_count")),
            open_issue_count=_int(
                _first(data, "open_issue_count", "open_issues_count")
            ),
            archived=_bool(data.get("archived")),
            empty_repo=_bool(data.get("empty_repo")),
            default_branch=str(data.get("default_branch") or ""),
            repository_files=tuple(str(item) for item in repository_files),
            raw=dict(data),
        )

    from_dict = from_gitlab


@dataclass(slots=True)
class Pipeline(SerializableModel):
    id: int | str | None
    project_id: int | str | None
    status: str
    ref: str = ""
    sha: str = ""
    source: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration: float | None = None
    web_url: str = ""
    raw: dict[str, Any] | None = None

    @property
    def activity_at(self) -> datetime | None:
        return latest_datetime(
            [self.finished_at, self.updated_at, self.started_at, self.created_at]
        )

    @classmethod
    def from_gitlab(
        cls, data: Mapping[str, Any], *, project_id: int | str | None = None
    ) -> "Pipeline":
        if not isinstance(data, Mapping):
            raise TypeError("Pipeline data must be a mapping")
        return cls(
            id=_identifier(data.get("id")),
            project_id=_identifier(data.get("project_id", project_id)),
            status=str(data.get("status") or "unknown").lower(),
            ref=str(data.get("ref") or ""),
            sha=str(data.get("sha") or ""),
            source=str(data.get("source") or ""),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            started_at=parse_datetime(data.get("started_at")),
            finished_at=parse_datetime(data.get("finished_at")),
            duration=_float(_first(data, "duration", "duration_seconds")),
            web_url=str(data.get("web_url") or ""),
            raw=dict(data),
        )

    from_dict = from_gitlab


@dataclass(slots=True)
class Artifact(SerializableModel):
    id: int | str | None
    project_id: int | str | None
    pipeline_id: int | str | None = None
    job_id: int | str | None = None
    name: str = ""
    filename: str = ""
    file_type: str = "archive"
    size: int = 0
    created_at: datetime | None = None
    expire_at: datetime | None = None
    erased_at: datetime | None = None
    ref: str = ""
    job_name: str = ""
    job_status: str = ""
    raw: dict[str, Any] | None = None

    @classmethod
    def from_gitlab(
        cls,
        data: Mapping[str, Any],
        *,
        project_id: int | str | None = None,
        job: Mapping[str, Any] | None = None,
    ) -> "Artifact":
        if not isinstance(data, Mapping):
            raise TypeError("Artifact data must be a mapping")
        job_data = job if isinstance(job, Mapping) else data
        artifact_file = data.get("artifacts_file")
        artifact_file = artifact_file if isinstance(artifact_file, Mapping) else {}
        pipeline = job_data.get("pipeline")
        pipeline = pipeline if isinstance(pipeline, Mapping) else {}
        commit = job_data.get("commit")
        commit = commit if isinstance(commit, Mapping) else {}
        filename = str(
            data.get("filename")
            or artifact_file.get("filename")
            or data.get("artifact_name")
            or data.get("name")
            or ""
        )
        job_id = _identifier(_first(data, "job_id", default=job_data.get("id")))
        return cls(
            id=_identifier(data.get("artifact_id") or data.get("id") or job_id),
            project_id=_identifier(data.get("project_id", project_id)),
            pipeline_id=_identifier(
                _first(data, "pipeline_id", default=pipeline.get("id"))
            ),
            job_id=job_id,
            name=str(
                data.get("artifact_name")
                or data.get("name")
                or job_data.get("name")
                or filename
            ),
            filename=filename,
            file_type=str(data.get("file_type") or "archive"),
            size=_int(
                _first(
                    data,
                    "size",
                    "artifact_size_bytes",
                    "artifact_size",
                    default=artifact_file.get("size"),
                )
            ),
            created_at=parse_datetime(
                data.get("created_at") or job_data.get("created_at")
            ),
            expire_at=parse_datetime(
                data.get("expire_at")
                or data.get("expires_at")
                or job_data.get("artifacts_expire_at")
            ),
            erased_at=parse_datetime(data.get("erased_at") or job_data.get("erased_at")),
            ref=str(data.get("ref") or job_data.get("ref") or commit.get("id") or ""),
            job_name=str(data.get("job_name") or job_data.get("name") or ""),
            job_status=str(data.get("job_status") or job_data.get("status") or "").lower(),
            raw=dict(data),
        )

    from_dict = from_gitlab


@dataclass(slots=True)
class Branch(SerializableModel):
    project_id: int | str | None
    name: str
    merged: bool = False
    protected: bool = False
    default: bool = False
    developers_can_push: bool = False
    developers_can_merge: bool = False
    can_push: bool = False
    web_url: str = ""
    commit_id: str = ""
    committed_at: datetime | None = None
    author_name: str = ""
    raw: dict[str, Any] | None = None

    @classmethod
    def from_gitlab(
        cls, data: Mapping[str, Any], *, project_id: int | str | None = None
    ) -> "Branch":
        if not isinstance(data, Mapping):
            raise TypeError("Branch data must be a mapping")
        commit = data.get("commit")
        commit = commit if isinstance(commit, Mapping) else {}
        return cls(
            project_id=_identifier(data.get("project_id", project_id)),
            name=str(data.get("name") or ""),
            merged=_bool(data.get("merged")),
            protected=_bool(data.get("protected")),
            default=_bool(data.get("default")),
            developers_can_push=_bool(data.get("developers_can_push")),
            developers_can_merge=_bool(data.get("developers_can_merge")),
            can_push=_bool(data.get("can_push")),
            web_url=str(data.get("web_url") or ""),
            commit_id=str(commit.get("id") or data.get("commit_id") or ""),
            committed_at=parse_datetime(
                commit.get("committed_date")
                or commit.get("created_at")
                or data.get("committed_at")
                or data.get("commit_committed_date")
                or data.get("last_commit_at")
            ),
            author_name=str(
                commit.get("author_name")
                or data.get("author_name")
                or data.get("commit_author_name")
                or ""
            ),
            raw=dict(data),
        )

    from_dict = from_gitlab


ModelT = TypeVar("ModelT", Project, Pipeline, Artifact, Branch)


def as_project(value: Project | Mapping[str, Any]) -> Project:
    return value if isinstance(value, Project) else Project.from_gitlab(value)


def as_pipeline(value: Pipeline | Mapping[str, Any]) -> Pipeline:
    return value if isinstance(value, Pipeline) else Pipeline.from_gitlab(value)


def as_artifact(value: Artifact | Mapping[str, Any]) -> Artifact:
    return value if isinstance(value, Artifact) else Artifact.from_gitlab(value)


def as_branch(value: Branch | Mapping[str, Any]) -> Branch:
    return value if isinstance(value, Branch) else Branch.from_gitlab(value)


__all__ = [
    "Artifact",
    "Branch",
    "Pipeline",
    "Project",
    "UTC",
    "as_artifact",
    "as_branch",
    "as_pipeline",
    "as_project",
    "days_since",
    "isoformat_utc",
    "latest_datetime",
    "parse_datetime",
    "utc_now",
]
