"""Generate cleanup summaries with deterministic and opt-in LLM backends."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from src.config import Settings

LOGGER = logging.getLogger(__name__)


def _number(mapping: Mapping[str, Any], *names: str, default: float = 0) -> float:
    for name in names:
        value = mapping.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return float(default)


def _kpis(analysis: Mapping[str, Any]) -> dict[str, float]:
    candidate = analysis.get("kpis") or analysis.get("platform_kpis")
    if not isinstance(candidate, Mapping):
        platform = analysis.get("platform")
        if isinstance(platform, Mapping):
            candidate = platform.get("kpis") or platform.get("summary") or platform
    if not isinstance(candidate, Mapping):
        candidate = {}

    projects = analysis.get("projects", [])
    inactive = analysis.get("inactive_projects", [])
    duplicates = analysis.get("duplicate_repositories", analysis.get("duplicate_candidates", []))
    stale = analysis.get("stale_artifacts", [])
    large = analysis.get("large_projects", analysis.get("large_repositories", []))
    cicd = analysis.get("cicd", {})
    if not isinstance(cicd, Mapping):
        cicd = {}

    return {
        "total_projects": _number(candidate, "total_projects", default=len(projects)),
        "inactive_projects": _number(candidate, "inactive_projects", default=len(inactive)),
        "duplicate_candidates": _number(
            candidate,
            "duplicate_candidates",
            "duplicate_repository_candidates",
            default=len(duplicates),
        ),
        "large_repositories": _number(
            candidate, "large_repositories", "large_projects", default=len(large)
        ),
        "large_artifacts": _number(candidate, "large_artifacts"),
        "artifact_retention_issues": _number(candidate, "artifact_retention_issues"),
        "artifact_heavy_projects": _number(candidate, "artifact_heavy_projects"),
        "stale_artifacts": _number(candidate, "stale_artifacts", default=len(stale)),
        "projects_without_ci": _number(
            candidate,
            "projects_without_ci",
            default=_number(cicd, "projects_without_ci", "projects_without_pipelines"),
        ),
        "pipeline_success_rate": _number(
            candidate,
            "pipeline_success_rate",
            default=_number(cicd, "pipeline_success_rate", "success_rate"),
        ),
        "ci_cd_adoption_rate": _number(candidate, "ci_cd_adoption_rate"),
        "recent_commits": _number(candidate, "recent_commits"),
        "active_developers_recent_window": _number(
            candidate, "active_developers_recent_window"
        ),
        "storage_cleanup_potential_mb": _number(
            candidate,
            "storage_cleanup_potential_mb",
            "cleanup_potential_mb",
        ),
    }


def _priority_actions(kpis: Mapping[str, float]) -> list[str]:
    actions: list[str] = []
    if kpis["inactive_projects"]:
        actions.append(
            "Review inactive projects with their owners before archiving; require an approval record."
        )
    if (
        kpis["stale_artifacts"]
        or kpis["artifact_retention_issues"]
        or kpis["storage_cleanup_potential_mb"]
    ):
        actions.append(
            "Validate artifact retention rules in a dry run, then apply deletion only through an approved change."
        )
    if kpis["duplicate_candidates"]:
        actions.append(
            "Confirm duplicate candidates by ownership and content before proposing repository consolidation."
        )
    if kpis["projects_without_ci"]:
        actions.append(
            "Meet repository owners to distinguish valid exceptions from CI/CD adoption gaps."
        )
    if kpis["pipeline_success_rate"] and kpis["pipeline_success_rate"] < 80:
        actions.append("Triage recurring pipeline failures by project and failure stage.")
    if not actions:
        actions.append(
            "Continue scheduled measurement and review threshold calibration with platform owners."
        )
    return actions


def deterministic_summary(analysis: Mapping[str, Any]) -> str:
    """Produce a factual summary that is always available and safe for CI."""
    kpis = _kpis(analysis)
    actions = _priority_actions(kpis)
    success_rate = kpis["pipeline_success_rate"]
    success_text = f"{success_rate:.1f}%" if success_rate else "not available"
    cleanup_gb = kpis["storage_cleanup_potential_mb"] / 1024

    lines = [
        "# GitLab Platform Analytics Executive Summary",
        "",
        "## Findings",
        "",
        f"- Projects analyzed: {int(kpis['total_projects'])}",
        f"- Inactive project candidates: {int(kpis['inactive_projects'])}",
        f"- Possible duplicate repository pairs/groups: {int(kpis['duplicate_candidates'])}",
        f"- Large repository candidates: {int(kpis['large_repositories'])}",
        f"- Large artifact candidates: {int(kpis['large_artifacts'])}",
        f"- Artifact-retention issues: {int(kpis['artifact_retention_issues'])}",
        f"- Stale artifact candidates: {int(kpis['stale_artifacts'])}",
        f"- Projects without detected CI/CD: {int(kpis['projects_without_ci'])}",
        f"- Pipeline success rate: {success_text}",
        f"- CI/CD adoption rate: {kpis['ci_cd_adoption_rate']:.1f}%",
        f"- Recent commit records / active developers: {int(kpis['recent_commits'])} / {int(kpis['active_developers_recent_window'])}",
        f"- Estimated cleanup potential: {kpis['storage_cleanup_potential_mb']:.1f} MB ({cleanup_gb:.2f} GB)",
        "",
        "## Recommended next actions",
        "",
        *[f"{index}. {action}" for index, action in enumerate(actions, start=1)],
        "",
        "> Recommendations are review candidates, not deletion instructions. Validate ownership, retention, legal, and recovery requirements before archive or deletion.",
        "",
    ]
    return "\n".join(lines)


def _compact_evidence(analysis: Mapping[str, Any]) -> dict[str, Any]:
    """Limit the prompt to measured aggregates and bounded candidate evidence."""
    evidence: dict[str, Any] = {"kpis": _kpis(analysis)}
    for key in (
        "inactive_projects",
        "duplicate_repositories",
        "duplicate_candidates",
        "large_projects",
        "large_repositories",
        "stale_artifacts",
    ):
        value = analysis.get(key)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            evidence[key] = list(value[:20])
    return evidence


def _extract_openai_text(payload: Mapping[str, Any]) -> str:
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    pieces: list[str] = []
    output = payload.get("output", [])
    if isinstance(output, Sequence):
        for item in output:
            if not isinstance(item, Mapping):
                continue
            content = item.get("content", [])
            if not isinstance(content, Sequence):
                continue
            for part in content:
                if isinstance(part, Mapping) and part.get("type") == "output_text":
                    text = part.get("text")
                    if isinstance(text, str):
                        pieces.append(text)
    return "\n".join(pieces).strip()


class RecommendationSummarizer:
    """Opt-in LLM summary with a deterministic fallback for every failure mode."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def summarize(self, analysis: Mapping[str, Any], provider: str = "auto") -> tuple[str, str]:
        fallback = deterministic_summary(analysis)
        if provider == "rules" or not self.settings.enable_external_llm:
            return fallback, "rules"

        selected = provider
        if selected == "auto":
            if self.settings.ollama_url:
                selected = "ollama"
            elif self.settings.openai_api_key:
                selected = "openai"
            else:
                return fallback, "rules"

        try:
            if selected == "ollama":
                return self._ollama(analysis), "ollama"
            if selected == "openai":
                return self._openai(analysis), "openai"
            raise ValueError(f"Unsupported summary provider: {selected}")
        except (
            HTTPError,
            URLError,
            TimeoutError,
            ValueError,
            KeyError,
            json.JSONDecodeError,
        ) as exc:
            LOGGER.warning("GenAI summary failed; using rules fallback: %s", exc)
            return fallback, "rules-fallback"

    @staticmethod
    def _prompt(analysis: Mapping[str, Any]) -> str:
        evidence = json.dumps(_compact_evidence(analysis), ensure_ascii=False, default=str)
        return (
            "You are a GitLab platform analyst. Summarize only the supplied measured evidence. "
            "Do not invent causes, owners, savings, or activity. Use short Markdown sections for "
            "findings, prioritized actions, and caveats. Treat every cleanup item as a review "
            "candidate and explicitly require human approval before archive or deletion.\n\n"
            f"Evidence:\n{evidence}"
        )

    def _ollama(self, analysis: Mapping[str, Any]) -> str:
        if not self.settings.ollama_url:
            raise ValueError("OLLAMA_URL is not configured")
        payload = {
            "model": self.settings.ollama_model,
            "prompt": self._prompt(analysis),
            "stream": False,
        }
        response = self._post_json(f"{self.settings.ollama_url}/api/generate", payload)
        text = response.get("response")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Ollama returned no summary text")
        return text.strip() + "\n"

    def _openai(self, analysis: Mapping[str, Any]) -> str:
        if not self.settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY is not configured")
        payload = {
            "model": self.settings.openai_model,
            "input": self._prompt(analysis),
            "reasoning": {"effort": "low"},
            "text": {"verbosity": "low"},
            "store": False,
        }
        response = self._post_json(
            f"{self.settings.openai_base_url}/responses",
            payload,
            headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
        )
        text = _extract_openai_text(response)
        if not text:
            raise ValueError("OpenAI returned no summary text")
        return text + "\n"

    def _post_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        request_headers = {"Content-Type": "application/json"}
        request_headers.update(headers or {})
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=request_headers,
            method="POST",
        )
        with urlopen(request, timeout=self.settings.request_timeout_seconds) as response:
            decoded = json.loads(response.read().decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("GenAI provider returned an invalid JSON object")
        return decoded
