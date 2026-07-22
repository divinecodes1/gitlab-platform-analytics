"""Command-line entry point for collection, analytics, reporting, and serving."""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.analytics.platform_usage_analyzer import PlatformUsageAnalyzer
from src.collectors.artifact_collector import ArtifactCollector
from src.collectors.branch_collector import BranchCollector
from src.collectors.gitlab_collector import GitLabCollector
from src.collectors.pipeline_collector import PipelineCollector
from src.config import Settings, load_env_file
from src.genai.recommendation_summarizer import RecommendationSummarizer
from src.gitlab_client import GitLabClient
from src.models import Artifact, Branch, Pipeline, Project, parse_datetime
from src.reporting import (
    ElasticsearchSink,
    export_tableau_workbooks,
    render_prometheus_metrics,
    write_csv,
    write_html_report,
    write_json_report,
)
from src.service import serve
from src.utils.helpers import atomic_write_text, read_json
from src.utils.logger import configure_logging

LOGGER = logging.getLogger(__name__)

DATASET_FILES = {
    "projects": "projects.json",
    "pipelines": "pipelines.json",
    "artifacts": "artifacts.json",
    "branches": "branches.json",
    "commits": "commits.json",
}


def _list_payload(path: Path) -> list[dict[str, Any]]:
    payload = read_json(path, default=[])
    if isinstance(payload, dict):
        payload = payload.get("items", payload.get("data", []))
    if not isinstance(payload, list):
        raise ValueError(f"{path} must contain a JSON array")
    if not all(isinstance(item, dict) for item in payload):
        raise ValueError(f"{path} must contain only JSON objects")
    return payload


def load_dataset(directory: Path) -> dict[str, list[dict[str, Any]]]:
    projects_path = directory / DATASET_FILES["projects"]
    if not projects_path.exists():
        raise FileNotFoundError(f"Required project dataset not found: {projects_path}")
    dataset: dict[str, list[dict[str, Any]]] = {}
    for key, filename in DATASET_FILES.items():
        path = directory / filename
        dataset[key] = _list_payload(path) if path.exists() else []
    return dataset


def collect_live(settings: Settings) -> dict[str, list[dict[str, Any]]]:
    """Collect a full snapshot from GitLab and persist raw JSON files."""
    client = GitLabClient(
        settings.gitlab_url,
        settings.gitlab_token,
        timeout=settings.request_timeout_seconds,
    )
    project_collector = GitLabCollector(client)
    pipeline_collector = PipelineCollector(client)
    artifact_collector = ArtifactCollector(client)
    branch_collector = BranchCollector(client)

    LOGGER.info("Collecting GitLab projects", extra={"group_id": settings.gitlab_group_id})
    if settings.gitlab_group_id is None and settings.gitlab_token is None:
        raise ValueError(
            "Live collection without a token requires GITLAB_GROUP_ID to avoid an unbounded public-project query"
        )
    projects = project_collector.collect_projects(
        group_id=settings.gitlab_group_id,
        membership=True if settings.gitlab_group_id is None else None,
        save_to=settings.raw_dir / "projects.json",
    )
    LOGGER.info("Collecting pipeline metadata for %d project(s)", len(projects))
    pipelines = pipeline_collector.collect_pipelines(
        projects, save_to=settings.raw_dir / "pipelines.json"
    )
    LOGGER.info("Collecting artifact metadata")
    artifacts = artifact_collector.collect_artifacts(
        projects, save_to=settings.raw_dir / "artifacts.json"
    )
    LOGGER.info("Collecting branch metadata")
    branches = branch_collector.collect_branches(
        projects, save_to=settings.raw_dir / "branches.json"
    )
    commit_since = (datetime.now(UTC) - timedelta(days=settings.commit_lookback_days)).isoformat()
    LOGGER.info("Collecting commits from the last %d day(s)", settings.commit_lookback_days)
    commits = branch_collector.collect_commits(
        projects,
        since=commit_since,
        save_to=settings.raw_dir / "commits.json",
    )
    return {
        "projects": projects,
        "pipelines": pipelines,
        "artifacts": artifacts,
        "branches": branches,
        "commits": commits,
    }


def _models(
    dataset: Mapping[str, Sequence[Mapping[str, Any]]],
) -> tuple[list[Project], list[Pipeline], list[Artifact], list[Branch]]:
    projects = [Project.from_gitlab(item) for item in dataset.get("projects", [])]
    pipelines = [Pipeline.from_gitlab(item) for item in dataset.get("pipelines", [])]
    artifacts = [Artifact.from_gitlab(item) for item in dataset.get("artifacts", [])]
    branches = [Branch.from_gitlab(item) for item in dataset.get("branches", [])]
    return projects, pipelines, artifacts, branches


def _project_usage_rows(
    projects: Sequence[Project],
    analysis: Mapping[str, Any],
    commits: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    inactivity = {
        str(item.get("project_id")): item
        for item in analysis.get("inactive_projects", [])
        if isinstance(item, Mapping)
    }
    storage = analysis.get("storage", {})
    storage_projects = storage.get("projects", []) if isinstance(storage, Mapping) else []
    storage_by_id = {
        str(item.get("project_id")): item for item in storage_projects if isinstance(item, Mapping)
    }
    cicd = analysis.get("cicd", {})
    cicd_projects = cicd.get("projects", []) if isinstance(cicd, Mapping) else []
    cicd_by_id = {
        str(item.get("project_id")): item for item in cicd_projects if isinstance(item, Mapping)
    }
    cleanup_by_id = {
        str(item.get("project_id")): item
        for item in analysis.get("cleanup_candidates", [])
        if isinstance(item, Mapping)
    }
    recent_commits = Counter(str(commit.get("project_id")) for commit in commits)

    rows: list[dict[str, Any]] = []
    for project in projects:
        key = str(project.id)
        storage_row = storage_by_id.get(key, {})
        cicd_row = cicd_by_id.get(key, {})
        inactivity_row = inactivity.get(key, {})
        cleanup_row = cleanup_by_id.get(key, {})
        rows.append(
            {
                **project.to_dict(),
                "repository_size_mb": storage_row.get(
                    "repository_size_mb", project.repository_size_mb
                ),
                "storage_size_mb": storage_row.get("storage_size_mb", project.storage_size_mb),
                "artifact_size_mb": storage_row.get("artifact_size_mb", 0),
                "pipeline_success_rate": cicd_row.get("pipeline_success_rate", 0),
                "has_ci": cicd_row.get("has_ci", False),
                "inactive": bool(inactivity_row),
                "days_inactive": inactivity_row.get("days_inactive"),
                "cleanup_score": cleanup_row.get("cleanup_score", 0),
                "cleanup_priority": cleanup_row.get("cleanup_priority", "None"),
                "recent_commit_count": recent_commits[key],
            }
        )
    return rows


def _pipeline_rows(
    pipelines: Sequence[Pipeline], projects: Sequence[Project]
) -> list[dict[str, Any]]:
    names = {str(project.id): project.name for project in projects}
    rows: list[dict[str, Any]] = []
    for pipeline in pipelines:
        row = pipeline.to_dict()
        row["pipeline_id"] = row.pop("id", None)
        row["project_name"] = names.get(str(pipeline.project_id), "")
        row["duration_seconds"] = row.get("duration")
        rows.append(row)
    return rows


def _canonicalize_analysis(
    analysis: dict[str, Any],
    projects: Sequence[Project],
    pipelines: Sequence[Pipeline],
    artifacts: Sequence[Artifact],
    branches: Sequence[Branch],
    commits: Sequence[Mapping[str, Any]],
    *,
    source: str,
) -> dict[str, Any]:
    kpis = analysis.setdefault("kpis", {})
    kpis.update(
        {
            "total_projects": kpis.get("total_projects_analyzed", len(projects)),
            "duplicate_candidates": kpis.get(
                "duplicate_repository_candidates", len(analysis.get("duplicate_repositories", []))
            ),
            "cleanup_candidates": kpis.get(
                "cleanup_opportunity_count", len(analysis.get("cleanup_candidates", []))
            ),
        }
    )
    for candidate in analysis.get("cleanup_candidates", []):
        if not isinstance(candidate, dict):
            continue
        candidate.setdefault("candidate_type", "project_review")
        candidate.setdefault("risk", candidate.get("cleanup_priority", "Review"))
        reasons = candidate.get("reasons", [])
        recommendations = candidate.get("recommendations", [])
        candidate.setdefault(
            "reason", "; ".join(map(str, reasons)) if isinstance(reasons, list) else str(reasons)
        )
        candidate.setdefault(
            "recommendation",
            "; ".join(map(str, recommendations))
            if isinstance(recommendations, list)
            else str(recommendations),
        )
        candidate.setdefault(
            "estimated_reclaim_mb", candidate.get("storage_cleanup_potential_mb", 0)
        )

    analysis["source"] = source
    analysis["projects"] = [project.to_dict() for project in projects]
    analysis["pipelines"] = _pipeline_rows(pipelines, projects)
    analysis["artifacts"] = [artifact.to_dict() for artifact in artifacts]
    analysis["branches"] = [branch.to_dict() for branch in branches]
    analysis["project_usage"] = _project_usage_rows(projects, analysis, commits)
    cicd = analysis.get("cicd", {})
    analysis["pipeline_trends"] = (
        cicd.get("pipeline_trends", []) if isinstance(cicd, Mapping) else []
    )
    commit_trends, active_developers = _commit_activity_trends(commits)
    analysis["developer_activity_trends"] = commit_trends
    analysis["kpis"]["recent_commits"] = len(commits)
    analysis["kpis"]["active_developers_recent_window"] = active_developers
    return analysis


def _commit_activity_trends(
    commits: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Aggregate commit behavior without publishing names, messages, or email addresses."""
    monthly: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"commit_count": 0, "authors": set(), "projects": set(), "verified": 0}
    )
    all_authors: set[str] = set()
    for commit in commits:
        timestamp = parse_datetime(commit.get("committed_date") or commit.get("created_at"))
        if timestamp is None:
            continue
        month = timestamp.strftime("%Y-%m")
        bucket = monthly[month]
        bucket["commit_count"] += 1
        author = str(commit.get("author_email") or commit.get("author_name") or "").casefold()
        if author:
            bucket["authors"].add(author)
            all_authors.add(author)
        project_id = commit.get("project_id")
        if project_id is not None:
            bucket["projects"].add(str(project_id))
        if str(commit.get("verification_status") or "").lower() in {"verified", "valid"}:
            bucket["verified"] += 1
    trends = [
        {
            "month": month,
            "commit_count": values["commit_count"],
            "active_developer_count": len(values["authors"]),
            "active_project_count": len(values["projects"]),
            "verified_commit_rate": round(values["verified"] / values["commit_count"] * 100, 2),
        }
        for month, values in sorted(monthly.items())
    ]
    return trends, len(all_authors)


def _elasticsearch_documents(analysis: Mapping[str, Any]) -> list[dict[str, Any]]:
    generated_at = analysis.get("generated_at")
    documents: list[dict[str, Any]] = [
        {
            "event_type": "platform_kpis",
            "@timestamp": generated_at,
            **dict(analysis.get("kpis", {})),
        }
    ]
    for event_type, key in (
        ("cleanup_candidate", "cleanup_candidates"),
        ("inactive_project", "inactive_projects"),
        ("duplicate_repository", "duplicate_repositories"),
        ("pipeline_trend", "pipeline_trends"),
    ):
        value = analysis.get(key, [])
        if not isinstance(value, Sequence):
            continue
        for record in value:
            if isinstance(record, Mapping):
                documents.append(
                    {"event_type": event_type, "@timestamp": generated_at, **dict(record)}
                )
    return documents


def _write_ndjson(path: Path, documents: Sequence[Mapping[str, Any]]) -> None:
    lines = [json.dumps(document, default=str, ensure_ascii=False) for document in documents]
    atomic_write_text(path, "\n".join(lines) + "\n")


def write_reports(
    settings: Settings,
    analysis: dict[str, Any],
    *,
    summary_provider: str,
    export_elasticsearch: bool,
) -> list[Path]:
    settings.ensure_directories()
    summary, provider_used = RecommendationSummarizer(settings).summarize(
        analysis, provider=summary_provider
    )
    analysis["summary_provider"] = provider_used

    created = [
        write_json_report(settings.output_dir / "analysis_snapshot.json", analysis),
        write_csv(
            settings.output_dir / "cleanup_report.csv",
            analysis.get("cleanup_candidates", []),
        ),
        write_csv(
            settings.output_dir / "platform_usage_report.csv",
            analysis.get("project_usage", []),
        ),
        write_csv(
            settings.output_dir / "pipeline_trends_report.csv",
            analysis.get("pipeline_trends", []),
        ),
        write_html_report(settings.output_dir / "executive_summary.html", analysis),
    ]
    created.extend(export_tableau_workbooks(settings.output_dir, analysis))
    summary_path = settings.output_dir / "executive_summary.md"
    atomic_write_text(summary_path, summary)
    created.append(summary_path)
    metrics_path = settings.output_dir / "metrics.prom"
    atomic_write_text(metrics_path, render_prometheus_metrics(analysis.get("kpis", {}), analysis))
    created.append(metrics_path)

    documents = _elasticsearch_documents(analysis)
    ndjson_path = settings.output_dir / "elasticsearch_export.ndjson"
    _write_ndjson(ndjson_path, documents)
    created.append(ndjson_path)

    if export_elasticsearch and settings.elasticsearch_url:
        count = ElasticsearchSink(
            settings.elasticsearch_url,
            settings.elasticsearch_index_prefix,
            settings.request_timeout_seconds,
        ).index_documents(documents)
        LOGGER.info("Indexed %d analytics document(s) into Elasticsearch", count)
    return created


def run_pipeline(
    settings: Settings,
    *,
    source: str = "auto",
    as_of: str | None = None,
    summary_provider: str = "auto",
    export_elasticsearch: bool = False,
) -> dict[str, Any]:
    settings.ensure_directories()
    selected = source
    if selected == "auto":
        selected = "live" if settings.gitlab_token else "sample"
    if selected == "live":
        dataset = collect_live(settings)
    elif selected == "raw":
        dataset = load_dataset(settings.raw_dir)
    elif selected == "sample":
        dataset = load_dataset(settings.sample_dir)
    else:
        raise ValueError(f"Unsupported source: {source}")

    projects, pipelines, artifacts, branches = _models(dataset)
    reference = parse_datetime(as_of) if as_of else datetime.now(UTC)
    commit_cutoff = reference - timedelta(days=settings.commit_lookback_days)
    commits = [
        commit
        for commit in dataset.get("commits", [])
        if (timestamp := parse_datetime(commit.get("committed_date") or commit.get("created_at")))
        is not None
        and timestamp >= commit_cutoff
    ]
    analyzer = PlatformUsageAnalyzer(
        inactivity_days=settings.inactivity_days,
        duplicate_similarity_threshold=settings.duplicate_threshold,
        large_repository_threshold_mb=settings.large_repository_mb,
        large_artifact_threshold_mb=settings.large_artifact_mb,
        excessive_artifact_storage_mb=settings.excessive_artifact_storage_mb,
        stale_artifact_days=settings.stale_artifact_days,
    )
    analysis = analyzer.analyze(projects, pipelines, artifacts, branches, now=reference)
    analysis = _canonicalize_analysis(
        analysis,
        projects,
        pipelines,
        artifacts,
        branches,
        commits,
        source=selected,
    )
    write_json_report(settings.processed_dir / "latest_analysis.json", analysis)
    created = write_reports(
        settings,
        analysis,
        summary_provider=summary_provider,
        export_elasticsearch=export_elasticsearch,
    )
    LOGGER.info(
        "Analytics complete: %d project(s), %d report artifact(s)",
        len(projects),
        len(created),
    )
    return analysis


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gitlab-analytics",
        description="Analyze GitLab usage and produce human-reviewed cleanup recommendations.",
    )
    parser.add_argument("--log-level", default=None)
    parser.add_argument("--json-logs", action="store_true")
    parser.add_argument(
        "--env-file", default=".env", help="dotenv file (existing environment wins)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="collect, analyze, and write reports")
    run.add_argument("--source", choices=("auto", "sample", "raw", "live"), default="auto")
    run.add_argument("--as-of", help="ISO-8601 analysis timestamp for repeatable demos")
    run.add_argument(
        "--summary-provider", choices=("auto", "rules", "ollama", "openai"), default="auto"
    )
    run.add_argument(
        "--export-elasticsearch",
        action="store_true",
        help="send documents to ELASTICSEARCH_URL in addition to writing NDJSON",
    )

    collect = subparsers.add_parser("collect", help="collect a raw GitLab snapshot")
    collect.set_defaults(source="live")

    server = subparsers.add_parser("serve", help="serve health, metrics, and aggregate summary")
    server.add_argument("--host", default="0.0.0.0")
    server.add_argument("--port", type=int, default=8080)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        load_env_file(args.env_file)
        settings = Settings.from_env()
        configure_logging(args.log_level or settings.log_level, json_output=args.json_logs)
        if args.command == "collect":
            settings.ensure_directories()
            dataset = collect_live(settings)
            LOGGER.info("Collected %d GitLab project(s)", len(dataset["projects"]))
            return 0
        if args.command == "run":
            analysis = run_pipeline(
                settings,
                source=args.source,
                as_of=args.as_of,
                summary_provider=args.summary_provider,
                export_elasticsearch=args.export_elasticsearch,
            )
            print(json.dumps({"source": analysis["source"], "kpis": analysis["kpis"]}, indent=2))
            return 0
        if args.command == "serve":
            if not 1 <= args.port <= 65535:
                parser.error("--port must be between 1 and 65535")
            settings.ensure_directories()
            serve(settings.output_dir, args.host, args.port)
            return 0
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        LOGGER.error("%s", exc)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
