"""GitLab metadata collectors."""

from .artifact_collector import (
    ArtifactCollector,
    normalize_artifact,
    normalize_artifacts,
    normalize_job,
)
from .branch_collector import BranchCollector, normalize_branch, normalize_commit
from .gitlab_collector import (
    GitLabCollector,
    ProjectCollector,
    normalize_project,
    save_json,
)
from .pipeline_collector import PipelineCollector, normalize_pipeline

__all__ = [
    "ArtifactCollector",
    "BranchCollector",
    "GitLabCollector",
    "PipelineCollector",
    "ProjectCollector",
    "normalize_artifact",
    "normalize_artifacts",
    "normalize_branch",
    "normalize_commit",
    "normalize_job",
    "normalize_pipeline",
    "normalize_project",
    "save_json",
]
