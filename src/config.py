"""Environment-backed configuration with safe, explicit defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


def _integer(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _boolean(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false, got {raw!r}")


def _safe_http_url(name: str, value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} must be an absolute HTTP(S) URL")
    return value.rstrip("/")


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings used by both batch and service modes."""

    gitlab_url: str
    gitlab_token: str | None
    gitlab_group_id: str | None
    output_dir: Path
    sample_dir: Path
    raw_dir: Path
    processed_dir: Path
    log_level: str
    inactivity_days: int
    archive_days: int
    large_repository_mb: int
    stale_artifact_days: int
    duplicate_threshold: int
    request_timeout_seconds: int
    elasticsearch_url: str | None
    elasticsearch_index_prefix: str
    ollama_url: str | None
    ollama_model: str
    openai_api_key: str | None
    openai_base_url: str
    openai_model: str
    enable_external_llm: bool

    @classmethod
    def from_env(cls) -> "Settings":
        gitlab_url = _safe_http_url(
            "GITLAB_URL", os.getenv("GITLAB_URL", "https://gitlab.com")
        )
        output_dir = Path(os.getenv("OUTPUT_DIR", "reports")).resolve()
        sample_dir = Path(os.getenv("SAMPLE_DATA_DIR", "data/sample")).resolve()
        raw_dir = Path(os.getenv("RAW_DATA_DIR", "data/raw")).resolve()
        processed_dir = Path(os.getenv("PROCESSED_DATA_DIR", "data/processed")).resolve()
        elasticsearch_raw = os.getenv("ELASTICSEARCH_URL", "").strip()
        ollama_raw = os.getenv("OLLAMA_URL", "").strip()

        return cls(
            gitlab_url=gitlab_url,
            gitlab_token=os.getenv("GITLAB_TOKEN") or None,
            gitlab_group_id=os.getenv("GITLAB_GROUP_ID") or None,
            output_dir=output_dir,
            sample_dir=sample_dir,
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            inactivity_days=_integer("INACTIVITY_DAYS", 90, 1),
            archive_days=_integer("ARCHIVE_DAYS", 365, 1),
            large_repository_mb=_integer("LARGE_REPOSITORY_MB", 500, 1),
            stale_artifact_days=_integer("STALE_ARTIFACT_DAYS", 30, 1),
            duplicate_threshold=_integer("DUPLICATE_THRESHOLD", 82, 1),
            request_timeout_seconds=_integer("REQUEST_TIMEOUT_SECONDS", 30, 1),
            elasticsearch_url=(
                _safe_http_url("ELASTICSEARCH_URL", elasticsearch_raw)
                if elasticsearch_raw
                else None
            ),
            elasticsearch_index_prefix=os.getenv(
                "ELASTICSEARCH_INDEX_PREFIX", "gitlab-platform-analytics"
            ),
            ollama_url=(
                _safe_http_url("OLLAMA_URL", ollama_raw) if ollama_raw else None
            ),
            ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2"),
            openai_api_key=os.getenv("OPENAI_API_KEY") or None,
            openai_base_url=_safe_http_url(
                "OPENAI_BASE_URL",
                os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            ),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-5.6-luna"),
            enable_external_llm=_boolean("ENABLE_EXTERNAL_LLM", False),
        )

    def ensure_directories(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.processed_dir.mkdir(parents=True, exist_ok=True)
