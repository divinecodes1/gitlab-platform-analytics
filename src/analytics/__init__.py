"""Public analytics API for GitLab platform insights."""

from src.analytics.cicd_usage_analyzer import (
    CICDAnalyzer,
    CICDUsageAnalyzer,
    analyze_cicd_usage,
    calculate_failure_rate,
    calculate_pipeline_failure_rate,
    calculate_pipeline_success_rate,
    calculate_success_rate,
)
from src.analytics.duplicate_repo_detector import (
    DuplicateRepoDetector,
    DuplicateRepositoryDetector,
    detect_duplicate_repositories,
    find_duplicate_repositories,
    normalize_repository_name,
)
from src.analytics.inactive_project_detector import (
    InactiveProjectDetector,
    detect_inactive_projects,
)
from src.analytics.platform_usage_analyzer import (
    PlatformAnalyzer,
    PlatformUsageAnalyzer,
    analyze_platform_usage,
    calculate_cleanup_score,
    cleanup_score_breakdown,
)
from src.analytics.storage_analyzer import (
    StorageAnalyzer,
    analyze_storage,
    bytes_to_gb,
    bytes_to_mb,
    detect_stale_artifacts,
)

__all__ = [
    "CICDAnalyzer",
    "CICDUsageAnalyzer",
    "DuplicateRepoDetector",
    "DuplicateRepositoryDetector",
    "InactiveProjectDetector",
    "PlatformAnalyzer",
    "PlatformUsageAnalyzer",
    "StorageAnalyzer",
    "analyze_cicd_usage",
    "analyze_platform_usage",
    "analyze_storage",
    "bytes_to_gb",
    "bytes_to_mb",
    "calculate_cleanup_score",
    "calculate_failure_rate",
    "calculate_pipeline_failure_rate",
    "calculate_pipeline_success_rate",
    "calculate_success_rate",
    "cleanup_score_breakdown",
    "detect_duplicate_repositories",
    "detect_inactive_projects",
    "detect_stale_artifacts",
    "find_duplicate_repositories",
    "normalize_repository_name",
]
