from __future__ import annotations

import csv
import json
from dataclasses import replace
from urllib.error import URLError

from src.config import Settings
from src.genai.recommendation_summarizer import RecommendationSummarizer, deterministic_summary
from src.reporting.elasticsearch_sink import ElasticsearchSink
from src.reporting.prometheus_exporter import render_prometheus_metrics
from src.reporting.tableau_exporter import export_tableau_workbooks


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


def test_deterministic_summary_is_evidence_grounded_and_requires_approval() -> None:
    summary = deterministic_summary(
        {
            "kpis": {
                "total_projects": 12,
                "inactive_projects": 3,
                "duplicate_candidates": 1,
                "stale_artifacts": 4,
                "projects_without_ci": 2,
                "pipeline_success_rate": 75,
                "storage_cleanup_potential_mb": 2048,
            }
        }
    )

    assert "Projects analyzed: 12" in summary
    assert "2.00 GB" in summary
    assert "human approval" in summary or "approval" in summary
    assert "archive or deletion" in summary


def test_prometheus_metrics_converts_percent_and_megabytes() -> None:
    output = render_prometheus_metrics(
        {"pipeline_success_rate": 80, "storage_cleanup_potential_mb": 2},
        {
            "inactive_project_age_buckets": {"365_plus_days": 3},
            "storage_by_namespace": [
                {
                    "namespace": "platform",
                    "storage_size_bytes": 1024,
                    "storage_cleanup_potential_bytes": 256,
                }
            ],
        },
    )

    assert "gitlab_analytics_pipeline_success_ratio" in output
    assert 'source="gitlab-platform-analytics"} 0.8' in output
    assert (
        'gitlab_analytics_cleanup_potential_bytes{source="gitlab-platform-analytics"} 2.09715e+06'
        in output
    )
    assert 'gitlab_analytics_inactive_age_bucket{bucket="365_plus_days"} 3' in output
    assert 'gitlab_analytics_namespace_storage_bytes{namespace="platform"} 1024' in output


def test_tableau_exports_have_stable_headers(tmp_path) -> None:
    paths = export_tableau_workbooks(
        tmp_path,
        {
            "projects": [
                {
                    "id": 7,
                    "name": "demo-service",
                    "namespace": {"full_path": "platform/demo"},
                    "statistics": {"repository_size": 1024},
                }
            ],
            "pipeline_trends": [
                {
                    "date": "2026-07-22",
                    "pipeline_count": 2,
                    "success_count": 1,
                    "failed_count": 1,
                    "success_rate": 50,
                    "failure_rate": 50,
                }
            ],
            "cleanup_candidates": [
                {
                    "candidate_type": "inactive_project",
                    "project_id": 7,
                    "project_name": "demo-service",
                    "reason": "No activity in 180 days",
                }
            ],
        },
    )

    assert len(paths) == 3
    with paths[0].open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["project_id"] == "7"
    assert rows[0]["project_name"] == "demo-service"
    assert "cleanup_score" in rows[0]


def test_openai_summary_uses_bounded_responses_request(monkeypatch) -> None:
    captured = {}

    def fake_open(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        captured["timeout"] = timeout
        return FakeResponse(
            {
                "output": [
                    {"content": [{"type": "output_text", "text": "## Findings\nEvidence only."}]}
                ]
            }
        )

    monkeypatch.setattr("src.genai.recommendation_summarizer.urlopen", fake_open)
    settings = replace(
        Settings.from_env(),
        enable_external_llm=True,
        openai_api_key="test-secret",
        openai_base_url="https://api.openai.test/v1",
    )

    summary, provider = RecommendationSummarizer(settings).summarize(
        {"kpis": {"total_projects": 2}}, provider="openai"
    )

    assert provider == "openai"
    assert "Evidence only" in summary
    assert captured["url"] == "https://api.openai.test/v1/responses"
    assert captured["body"]["store"] is False
    assert captured["body"]["reasoning"] == {"effort": "low"}
    assert "test-secret" not in json.dumps(captured["body"])


def test_ollama_failure_falls_back_to_deterministic_summary(monkeypatch) -> None:
    def fail_open(_request, timeout):
        raise URLError(f"offline after {timeout}s")

    monkeypatch.setattr("src.genai.recommendation_summarizer.urlopen", fail_open)
    settings = replace(
        Settings.from_env(),
        enable_external_llm=True,
        ollama_url="http://127.0.0.1:11434",
    )

    summary, provider = RecommendationSummarizer(settings).summarize(
        {"kpis": {"total_projects": 4}}, provider="ollama"
    )

    assert provider == "rules-fallback"
    assert "Projects analyzed: 4" in summary


def test_elasticsearch_sink_emits_bulk_ndjson(monkeypatch) -> None:
    captured = {}

    def fake_open(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = request.data.decode()
        captured["timeout"] = timeout
        return FakeResponse({"errors": False, "items": [{"index": {"status": 201}}]})

    monkeypatch.setattr("src.reporting.elasticsearch_sink.urlopen", fake_open)

    count = ElasticsearchSink("http://elastic.test:9200", "analytics", 7).index_documents(
        [{"event_type": "platform_kpis", "total_projects": 2}]
    )

    assert count == 1
    assert captured["url"] == "http://elastic.test:9200/_bulk"
    lines = captured["body"].splitlines()
    assert json.loads(lines[0])["index"]["_index"].startswith("analytics-")
    assert json.loads(lines[1])["event_type"] == "platform_kpis"
    assert captured["timeout"] == 7
