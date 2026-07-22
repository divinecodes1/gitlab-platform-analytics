"""Rules for identifying inactive GitLab projects."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence

from src.models import (
    Branch,
    Pipeline,
    Project,
    as_branch,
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
BranchInput = Branch | Mapping[str, Any]


def _project_key(value: int | str | None) -> str:
    return "" if value is None else str(value)


def _risk_for_age(age_days: int | None) -> str:
    if age_days is None:
        return "Unknown"
    if age_days >= 365:
        return "High"
    if age_days >= 180:
        return "Medium"
    if age_days >= 90:
        return "Low"
    return "None"


class InactiveProjectDetector:
    """Assess project inactivity using project, commit, branch and CI signals.

    A project is inactive when its latest known activity is at least
    ``inactivity_days`` old.  Open work can optionally prevent that decision via
    ``require_no_open_work``.  The default is intentionally useful for cleanup
    discovery: old repositories are still surfaced, while open issues and merge
    requests are called out as review warnings.
    """

    def __init__(
        self,
        inactivity_days: int = 90,
        *,
        threshold_days: int | None = None,
        require_no_open_work: bool = False,
    ) -> None:
        if threshold_days is not None:
            inactivity_days = threshold_days
        if inactivity_days < 1:
            raise ValueError("inactivity_days must be at least 1")
        self.inactivity_days = int(inactivity_days)
        self.require_no_open_work = require_no_open_work

    def assess(
        self,
        projects: Iterable[ProjectInput],
        *,
        pipelines: Iterable[PipelineInput] = (),
        branches: Iterable[BranchInput] = (),
        now: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        reference = parse_datetime(now) if now is not None else utc_now()
        assert reference is not None

        pipelines_by_project: dict[str, list[Pipeline]] = defaultdict(list)
        for value in pipelines:
            pipeline = as_pipeline(value)
            pipelines_by_project[_project_key(pipeline.project_id)].append(pipeline)

        branches_by_project: dict[str, list[Branch]] = defaultdict(list)
        for value in branches:
            branch = as_branch(value)
            branches_by_project[_project_key(branch.project_id)].append(branch)

        return [
            self.assess_project(
                as_project(value),
                pipelines=pipelines_by_project.get(_project_key(as_project(value).id), ()),
                branches=branches_by_project.get(_project_key(as_project(value).id), ()),
                now=reference,
            )
            for value in projects
        ]

    def assess_project(
        self,
        project: ProjectInput,
        *,
        pipelines: Iterable[PipelineInput] = (),
        branches: Iterable[BranchInput] = (),
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        item = as_project(project)
        reference = parse_datetime(now) if now is not None else utc_now()
        assert reference is not None
        pipeline_items = [as_pipeline(value) for value in pipelines]
        branch_items = [as_branch(value) for value in branches]

        latest_pipeline = latest_datetime(
            [item.last_pipeline_at, *(pipeline.activity_at for pipeline in pipeline_items)]
        )
        latest_commit = latest_datetime(
            [item.last_commit_at, *(branch.committed_at for branch in branch_items)]
        )
        latest_activity = latest_datetime(
            [item.last_activity_at, latest_pipeline, latest_commit]
        )
        activity_basis = "recorded_activity"
        if latest_activity is None and item.created_at is not None:
            latest_activity = item.created_at
            activity_basis = "created_at_fallback"

        age = days_since(latest_activity, now=reference)
        stale_by_age = age is not None and age >= self.inactivity_days
        no_open_work = (
            item.open_merge_request_count <= 0 and item.open_issue_count <= 0
        )
        inactive = stale_by_age and (
            no_open_work if self.require_no_open_work else True
        )

        reasons: list[str] = []
        warnings: list[str] = []
        if age is None:
            reasons.append("No usable activity timestamp")
        elif stale_by_age:
            reasons.append(f"No recorded activity in {age} days")
        else:
            reasons.append(f"Activity recorded {age} days ago")

        pipeline_age = days_since(latest_pipeline, now=reference)
        commit_age = days_since(latest_commit, now=reference)
        if latest_commit is None:
            reasons.append("No commit activity recorded")
        elif commit_age is not None and commit_age >= self.inactivity_days:
            reasons.append(f"No recent commits ({commit_age} days)")
        if latest_pipeline is None:
            reasons.append("No pipeline activity recorded")
        elif pipeline_age is not None and pipeline_age >= self.inactivity_days:
            reasons.append(f"No recent pipeline ({pipeline_age} days)")
        if item.open_merge_request_count <= 0:
            reasons.append("No open merge requests")
        else:
            warnings.append(f"{item.open_merge_request_count} open merge request(s)")
        if item.open_issue_count <= 0:
            reasons.append("No active issues")
        else:
            warnings.append(f"{item.open_issue_count} open issue(s)")

        risk = _risk_for_age(age) if inactive else "None"
        if inactive and (item.open_merge_request_count or item.open_issue_count):
            recommendation = "Confirm open work and ownership before archiving"
        elif age is not None and age >= 365:
            recommendation = "Prioritize archive review and storage cleanup"
        elif inactive:
            recommendation = "Review for archive or cleanup"
        elif age is None:
            recommendation = "Collect missing activity metadata before review"
        else:
            recommendation = "No inactivity action required"

        return {
            "project_id": item.id,
            "project_name": item.name,
            "path_with_namespace": item.path_with_namespace,
            "namespace": item.namespace,
            "inactive": inactive,
            "threshold_days": self.inactivity_days,
            "days_inactive": age,
            "risk": risk,
            "last_activity_at": isoformat_utc(latest_activity),
            "last_commit_at": isoformat_utc(latest_commit),
            "last_pipeline_at": isoformat_utc(latest_pipeline),
            "activity_basis": activity_basis if latest_activity is not None else "unknown",
            "open_merge_request_count": item.open_merge_request_count,
            "open_issue_count": item.open_issue_count,
            "reasons": reasons,
            "warnings": warnings,
            "recommendation": recommendation,
        }

    def detect(
        self,
        projects: Iterable[ProjectInput],
        *,
        pipelines: Iterable[PipelineInput] = (),
        branches: Iterable[BranchInput] = (),
        now: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        findings = self.assess(
            projects, pipelines=pipelines, branches=branches, now=now
        )
        return [finding for finding in findings if finding["inactive"]]

    detect_inactive_projects = detect


def detect_inactive_projects(
    projects: Iterable[ProjectInput],
    inactivity_days: int = 90,
    *,
    threshold_days: int | None = None,
    pipelines: Iterable[PipelineInput] = (),
    branches: Iterable[BranchInput] = (),
    now: datetime | str | None = None,
    require_no_open_work: bool = False,
) -> list[dict[str, Any]]:
    """Functional wrapper around :class:`InactiveProjectDetector`."""

    detector = InactiveProjectDetector(
        inactivity_days,
        threshold_days=threshold_days,
        require_no_open_work=require_no_open_work,
    )
    return detector.detect(projects, pipelines=pipelines, branches=branches, now=now)


__all__ = ["InactiveProjectDetector", "detect_inactive_projects"]
