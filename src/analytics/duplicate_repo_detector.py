"""Heuristic duplicate-repository detection with no required dependencies."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any, Iterable, Mapping

from src.models import Project, as_project


ProjectInput = Project | Mapping[str, Any]

_COPY_MARKERS = {
    "archive",
    "archived",
    "backup",
    "bak",
    "clone",
    "copy",
    "deprecated",
    "duplicate",
    "legacy",
    "old",
    "test",
    "tmp",
}
_TRAILING_VERSION = re.compile(r"^(?:v|ver|version)?\d+$")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _tokens(value: str) -> list[str]:
    return [token for token in _NON_ALNUM.sub(" ", value.lower()).split() if token]


def normalize_repository_name(name: str) -> str:
    """Remove punctuation and common copy/version suffixes from a repo name."""

    tokens = _tokens(name)
    while tokens and (
        tokens[-1] in _COPY_MARKERS or _TRAILING_VERSION.match(tokens[-1])
    ):
        tokens.pop()
    return " ".join(tokens)


def _ratio(left: str, right: str, *, use_rapidfuzz: bool = True) -> float:
    if not left or not right:
        return 0.0
    baseline = SequenceMatcher(None, left, right).ratio()
    if not use_rapidfuzz:
        return baseline
    try:
        from rapidfuzz.fuzz import ratio as rapid_ratio  # type: ignore[import-not-found]
    except (ImportError, ModuleNotFoundError):
        return baseline
    return max(baseline, float(rapid_ratio(left, right)) / 100.0)


def _jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    left_set = {item.lower().strip("/") for item in left if item}
    right_set = {item.lower().strip("/") for item in right if item}
    if not left_set or not right_set:
        return 0.0
    return len(left_set & right_set) / len(left_set | right_set)


def _threshold(value: float) -> float:
    converted = float(value)
    if converted > 1:
        converted /= 100.0
    if not 0 <= converted <= 1:
        raise ValueError("similarity threshold must be between 0 and 1 (or 0 and 100)")
    return converted


class DuplicateRepositoryDetector:
    """Compare project metadata and return likely duplicate pairs.

    Names dominate the score; descriptions, namespaces, and optional file-tree
    fixtures provide corroborating evidence.  ``rapidfuzz`` is used when
    installed but the standard-library result remains fully supported.
    """

    def __init__(
        self,
        similarity_threshold: float = 0.78,
        *,
        threshold: float | None = None,
        min_name_similarity: float = 0.60,
        use_rapidfuzz: bool = True,
    ) -> None:
        if threshold is not None:
            similarity_threshold = threshold
        self.similarity_threshold = _threshold(similarity_threshold)
        self.min_name_similarity = _threshold(min_name_similarity)
        self.use_rapidfuzz = use_rapidfuzz

    def compare(
        self, left: ProjectInput, right: ProjectInput
    ) -> dict[str, Any]:
        first = as_project(left)
        second = as_project(right)
        raw_left = " ".join(_tokens(first.name))
        raw_right = " ".join(_tokens(second.name))
        canonical_left = normalize_repository_name(first.name)
        canonical_right = normalize_repository_name(second.name)

        raw_name_score = _ratio(
            raw_left, raw_right, use_rapidfuzz=self.use_rapidfuzz
        )
        canonical_score = _ratio(
            canonical_left, canonical_right, use_rapidfuzz=self.use_rapidfuzz
        )
        copy_pattern = (
            canonical_left == canonical_right
            and canonical_left != ""
            and raw_left != raw_right
        )
        name_score = max(raw_name_score, canonical_score)

        description_score = 0.0
        if first.description.strip() and second.description.strip():
            description_score = _ratio(
                " ".join(_tokens(first.description)),
                " ".join(_tokens(second.description)),
                use_rapidfuzz=self.use_rapidfuzz,
            )
        namespace_score = 0.0
        if first.namespace and second.namespace:
            namespace_score = (
                1.0
                if first.namespace.lower() == second.namespace.lower()
                else _ratio(
                    first.namespace.lower(),
                    second.namespace.lower(),
                    use_rapidfuzz=self.use_rapidfuzz,
                )
            )
        structure_score = _jaccard(first.repository_files, second.repository_files)

        weighted: list[tuple[float, float]] = [(name_score, 0.70)]
        if first.description.strip() and second.description.strip():
            weighted.append((description_score, 0.12))
        if first.namespace and second.namespace:
            weighted.append((namespace_score, 0.10))
        if first.repository_files and second.repository_files:
            weighted.append((structure_score, 0.08))
        weight_total = sum(weight for _, weight in weighted)
        score = sum(value * weight for value, weight in weighted) / weight_total
        if copy_pattern:
            score = min(1.0, score + 0.04)

        enough_name_evidence = name_score >= self.min_name_similarity
        metadata_override = description_score >= 0.90 and structure_score >= 0.80
        is_duplicate = (
            score >= self.similarity_threshold
            and (enough_name_evidence or metadata_override)
        )

        reasons: list[str] = []
        if canonical_score >= 0.90:
            reasons.append("Very similar normalized project names")
        elif name_score >= self.min_name_similarity:
            reasons.append("Similar project names")
        if copy_pattern:
            reasons.append("Name contains a copy, archive, or version suffix")
        if namespace_score == 1.0:
            reasons.append("Same namespace")
        if description_score >= 0.80:
            reasons.append("Similar descriptions")
        if structure_score >= 0.70:
            reasons.append("Similar repository file structure")

        first_summary = {
            "id": first.id,
            "name": first.name,
            "path_with_namespace": first.path_with_namespace,
            "namespace": first.namespace,
        }
        second_summary = {
            "id": second.id,
            "name": second.name,
            "path_with_namespace": second.path_with_namespace,
            "namespace": second.namespace,
        }
        return {
            "project_a": first_summary,
            "project_b": second_summary,
            # Compatibility-friendly flat aliases are useful in CSV reporters.
            "project_1": first_summary,
            "project_2": second_summary,
            "similarity_score": round(score, 4),
            "similarity_percent": round(score * 100, 2),
            "name_similarity": round(name_score, 4),
            "description_similarity": round(description_score, 4),
            "namespace_similarity": round(namespace_score, 4),
            "structure_similarity": round(structure_score, 4),
            "is_duplicate": is_duplicate,
            "reasons": reasons,
            "recommendation": (
                "Review repositories for consolidation"
                if is_duplicate
                else "No duplicate action required"
            ),
        }

    def detect(self, projects: Iterable[ProjectInput]) -> list[dict[str, Any]]:
        items = [as_project(project) for project in projects]
        matches: list[dict[str, Any]] = []
        for left, right in combinations(items, 2):
            if left.id is not None and right.id is not None and str(left.id) == str(right.id):
                continue
            comparison = self.compare(left, right)
            if comparison["is_duplicate"]:
                matches.append(comparison)
        return sorted(
            matches,
            key=lambda item: (
                -item["similarity_score"],
                item["project_a"]["path_with_namespace"],
                item["project_b"]["path_with_namespace"],
            ),
        )

    find_duplicates = detect
    detect_duplicates = detect

    def group_duplicates(
        self,
        projects: Iterable[ProjectInput] | None = None,
        *,
        matches: Iterable[Mapping[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Join transitive duplicate pairs into review groups."""

        pair_list = list(matches) if matches is not None else self.detect(projects or ())
        parents: dict[str, str] = {}
        summaries: dict[str, dict[str, Any]] = {}

        def find(item: str) -> str:
            parents.setdefault(item, item)
            if parents[item] != item:
                parents[item] = find(parents[item])
            return parents[item]

        def union(left: str, right: str) -> None:
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parents[right_root] = left_root

        for pair in pair_list:
            left = dict(pair["project_a"])
            right = dict(pair["project_b"])
            left_key = str(left.get("id") or left.get("path_with_namespace"))
            right_key = str(right.get("id") or right.get("path_with_namespace"))
            summaries[left_key], summaries[right_key] = left, right
            union(left_key, right_key)

        grouped: dict[str, list[str]] = {}
        for key in summaries:
            grouped.setdefault(find(key), []).append(key)
        output: list[dict[str, Any]] = []
        for keys in grouped.values():
            key_set = set(keys)
            group_pairs = [
                pair
                for pair in pair_list
                if str(pair["project_a"].get("id") or pair["project_a"].get("path_with_namespace")) in key_set
                and str(pair["project_b"].get("id") or pair["project_b"].get("path_with_namespace")) in key_set
            ]
            output.append(
                {
                    "projects": [summaries[key] for key in sorted(keys)],
                    "pair_count": len(group_pairs),
                    "max_similarity_score": max(
                        (float(pair["similarity_score"]) for pair in group_pairs),
                        default=0.0,
                    ),
                    "recommendation": "Review group for consolidation",
                }
            )
        return sorted(output, key=lambda group: (-len(group["projects"]), -group["max_similarity_score"]))


DuplicateRepoDetector = DuplicateRepositoryDetector


def detect_duplicate_repositories(
    projects: Iterable[ProjectInput],
    similarity_threshold: float = 0.78,
    *,
    threshold: float | None = None,
) -> list[dict[str, Any]]:
    return DuplicateRepositoryDetector(
        similarity_threshold, threshold=threshold
    ).detect(projects)


find_duplicate_repositories = detect_duplicate_repositories


__all__ = [
    "DuplicateRepoDetector",
    "DuplicateRepositoryDetector",
    "detect_duplicate_repositories",
    "find_duplicate_repositories",
    "normalize_repository_name",
]
