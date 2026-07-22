from __future__ import annotations

from src.analytics.duplicate_repo_detector import (
    DuplicateRepositoryDetector,
    normalize_repository_name,
)


def test_copy_suffixes_produce_high_confidence_duplicate_pair() -> None:
    projects = [
        {
            "id": 1,
            "name": "auth-service",
            "path_with_namespace": "platform/auth-service",
            "namespace": {"full_path": "platform"},
            "description": "Identity and token service",
        },
        {
            "id": 2,
            "name": "auth-service-backup",
            "path_with_namespace": "platform/auth-service-backup",
            "namespace": {"full_path": "platform"},
            "description": "Identity and token service",
        },
        {
            "id": 3,
            "name": "billing-ledger",
            "path_with_namespace": "platform/billing-ledger",
            "namespace": {"full_path": "platform"},
        },
    ]

    matches = DuplicateRepositoryDetector(0.8, use_rapidfuzz=False).detect(projects)
    assert len(matches) == 1
    assert matches[0]["similarity_percent"] >= 90
    assert "suffix" in " ".join(matches[0]["reasons"]).lower()
    assert normalize_repository_name("auth-service-v2") == "auth service"


def test_transitive_duplicate_pairs_are_grouped() -> None:
    detector = DuplicateRepositoryDetector(0.75, use_rapidfuzz=False)
    projects = [
        {"id": 1, "name": "search-api"},
        {"id": 2, "name": "search-api-old"},
        {"id": 3, "name": "search-api-backup"},
    ]
    groups = detector.group_duplicates(projects)
    assert len(groups) == 1
    assert len(groups[0]["projects"]) == 3

