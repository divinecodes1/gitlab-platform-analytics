from __future__ import annotations

import json
from http import HTTPStatus
from pathlib import Path

import pytest

from src.config import Settings, load_env_file
from src.genai.recommendation_summarizer import RecommendationSummarizer
from src.main import main, run_pipeline
from src.service import AnalyticsState

ROOT = Path(__file__).resolve().parents[1]


def configured_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    monkeypatch.delenv("GITLAB_TOKEN_FILE", raising=False)
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path / "raw"))
    monkeypatch.setenv("PROCESSED_DATA_DIR", str(tmp_path / "processed"))
    monkeypatch.setenv("SAMPLE_DATA_DIR", str(ROOT / "data" / "sample"))
    monkeypatch.setenv("ENABLE_EXTERNAL_LLM", "false")
    return Settings.from_env()


def test_end_to_end_sample_pipeline_writes_every_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = configured_settings(tmp_path, monkeypatch)

    analysis = run_pipeline(
        settings,
        source="sample",
        as_of="2026-07-22T00:00:00Z",
        summary_provider="rules",
    )

    assert analysis["kpis"]["total_projects"] == 10
    assert analysis["kpis"]["inactive_projects"] == 4
    assert analysis["kpis"]["storage_cleanup_potential_mb"] == 640
    expected = {
        "analysis_snapshot.json",
        "cleanup_report.csv",
        "platform_usage_report.csv",
        "pipeline_trends_report.csv",
        "executive_summary.md",
        "executive_summary.html",
        "metrics.prom",
        "elasticsearch_export.ndjson",
        "tableau_project_usage.csv",
        "tableau_pipeline_trends.csv",
        "tableau_cleanup_candidates.csv",
    }
    assert expected <= {path.name for path in settings.output_dir.iterdir()}
    assert (settings.processed_dir / "latest_analysis.json").exists()


def test_cli_run_prints_aggregate_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configured_settings(tmp_path, monkeypatch)

    exit_code = main(
        [
            "run",
            "--source",
            "sample",
            "--as-of",
            "2026-07-22T00:00:00Z",
            "--summary-provider",
            "rules",
        ]
    )

    assert exit_code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["source"] == "sample"
    assert output["kpis"]["cleanup_candidates"] == 7


def test_settings_support_secret_files_and_direct_env_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token_file = tmp_path / "gitlab-token"
    token_file.write_text("from-file\n", encoding="utf-8")
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    monkeypatch.setenv("GITLAB_TOKEN_FILE", str(token_file))

    assert Settings.from_env().gitlab_token == "from-file"

    monkeypatch.setenv("GITLAB_TOKEN", "from-env")
    assert Settings.from_env().gitlab_token == "from-env"


def test_dotenv_loader_never_overrides_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# comment\nexport ANALYTICS_TEST_VALUE='from-file'\nEMPTY_VALUE=\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ANALYTICS_TEST_VALUE", "from-process")

    load_env_file(dotenv)

    assert __import__("os").environ["ANALYTICS_TEST_VALUE"] == "from-process"
    assert __import__("os").environ["EMPTY_VALUE"] == ""


def test_analytics_state_reports_startup_then_serves_snapshot(tmp_path: Path) -> None:
    state = AnalyticsState(tmp_path)
    status, health = state.health()
    assert status == HTTPStatus.SERVICE_UNAVAILABLE
    assert health["snapshot_available"] is False

    (tmp_path / "analysis_snapshot.json").write_text(
        json.dumps({"kpis": {"total_projects": 3}}), encoding="utf-8"
    )
    status, health = state.health()
    assert status == HTTPStatus.OK
    assert health["snapshot_available"] is True
    assert "gitlab_analytics_projects_total" in state.metrics()


def test_llm_provider_is_gated_by_explicit_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = configured_settings(tmp_path, monkeypatch)
    summary, provider = RecommendationSummarizer(settings).summarize(
        {"kpis": {"total_projects": 1}}, provider="openai"
    )

    assert provider == "rules"
    assert "Projects analyzed: 1" in summary
