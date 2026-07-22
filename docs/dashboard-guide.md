# Dashboard guide

The repository ships three complementary views of the same batch result:

- Grafana for scrape-to-scrape operational KPIs;
- Kibana for searchable analytics-event evidence; and
- Tableau-ready CSV files for business-style exploration.

All sample records and the sample results are synthetic. Dashboard findings remain human-review candidates only.

## Start and verify the local stack

```powershell
Copy-Item .env.example .env
# Edit .env: keep GITLAB_TOKEN empty for sample mode and set a strong Grafana password.
docker compose up --build --detach
docker compose ps
```

Compose waits for Elasticsearch, runs the analytics pipeline with `--source auto --export-elasticsearch`, and then starts the service. Check the data path in order:

```powershell
curl.exe --fail http://localhost:8080/health
curl.exe --fail http://localhost:8080/metrics
curl.exe --fail http://localhost:9090/api/v1/targets
curl.exe --fail http://localhost:9200/_cat/indices/gitlab-platform-analytics-*?v
```

The first build/start can take several minutes while images download and health checks settle.

## Grafana

Open `http://localhost:3000`, authenticate with `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD`, and open the **GitLab Platform Analytics** folder. Compose provisions both the Prometheus data source (`uid: prometheus`) and `dashboards/grafana-dashboard.json`; no UI import is required.

The dashboard uses `max(...)` rather than `sum(...)` so identical snapshots scraped from multiple service replicas are not double-counted.

| Dashboard value | Exact Prometheus metric | Unit / conversion |
| --- | --- | --- |
| Projects analyzed | `gitlab_analytics_projects_total` | count |
| Inactive projects | `gitlab_analytics_inactive_projects` | count |
| Duplicate candidates | `gitlab_analytics_duplicate_candidates` | count of projects that appear in a possible duplicate pair |
| Large repositories | `gitlab_analytics_large_repositories` | count |
| Stale artifacts | `gitlab_analytics_stale_artifacts` | count |
| Projects without CI/CD | `gitlab_analytics_projects_without_ci` | count |
| Pipeline success | `gitlab_analytics_pipeline_success_ratio` | ratio from 0–1; exporter converts KPI percent to ratio |
| Artifact cleanup potential | `gitlab_analytics_cleanup_potential_bytes` | bytes; exporter converts KPI MiB to bytes |
| Cleanup candidates | `gitlab_analytics_cleanup_candidates` | count |
| CI/CD adoption | `gitlab_analytics_ci_adoption_ratio` | ratio from 0–1 |
| Large artifacts | `gitlab_analytics_large_artifacts` | count |
| Artifact retention issues | `gitlab_analytics_artifact_retention_issues` | count |
| Repository storage | `gitlab_analytics_repository_storage_bytes` | bytes |
| Total project storage | `gitlab_analytics_total_storage_bytes` | bytes |
| Artifact storage | `gitlab_analytics_artifact_storage_bytes` | bytes |
| Recent commits | `gitlab_analytics_recent_commits` | count inside `COMMIT_LOOKBACK_DAYS` |
| Active recent developers | `gitlab_analytics_active_developers` | distinct normalized commit authors; not productivity |
| Inactive age bands | `gitlab_analytics_inactive_age_bucket{bucket=...}` | count per mutually exclusive age bucket |
| Namespace storage | `gitlab_analytics_namespace_storage_bytes{namespace=...}` | bytes per namespace |
| Namespace cleanup potential | `gitlab_analytics_namespace_cleanup_potential_bytes{namespace=...}` | stale artifact bytes per namespace |

Aggregate exporter metrics are gauges with `source="gitlab-platform-analytics"`; bucket and namespace gauges use their dimensional labels. The snapshot changes only when `run` executes; Prometheus creates a time series by scraping the current value every 15 seconds and retains it for 15 days in the Compose volume.

Useful PromQL checks:

```promql
up{job="gitlab-platform-analytics"}
max(gitlab_analytics_cleanup_candidates{source="gitlab-platform-analytics"})
max(gitlab_analytics_cleanup_potential_bytes{source="gitlab-platform-analytics"})
max(gitlab_analytics_pipeline_success_ratio{source="gitlab-platform-analytics"})
```

If panels show “No data,” verify the analytics health endpoint, then Prometheus **Status → Target health**. Expand the dashboard time range to include at least one scrape. The Prometheus alerts in `monitoring/prometheus/alerts.yml` cover service-down and slow-scrape conditions, not risky cleanup counts.

To import the dashboard into another Grafana instance, use **Dashboards → New → Import**, upload `dashboards/grafana-dashboard.json`, and map the Prometheus data source if its UID is not `prometheus`.

## Elasticsearch and Kibana

The batch exporter creates daily indexes named:

```text
gitlab-platform-analytics-YYYY.MM.DD
```

Each run indexes these `event_type` values:

| Event | Cardinality per run | Notable fields |
| --- | ---: | --- |
| `platform_kpis` | 1 | aggregate counts, rates, and storage totals |
| `cleanup_candidate` | one per scored project | score, priority, signals, recommendation, approval flag |
| `inactive_project` | one per inactive project | age, risk, timestamps, open work, reasons |
| `duplicate_repository` | one per candidate pair | both project summaries, similarity components |
| `pipeline_trend` | one per observed pipeline date | counts and success/failure rates |

The export does not include Python runtime/error logs. Use `--json-logs` with a separate log shipper if operational log search is needed; do not expect an “error logs” panel to populate from analytics documents.

### Import the saved objects

Open **Stack Management → Saved Objects → Import** and upload `dashboards/kibana-dashboard.ndjson`, enabling overwrite when replacing an older version. The bundle contains the `gitlab-platform-analytics-*` data view, five evidence searches, a KPI search, and the **GitLab Platform Analytics — Review Queue** dashboard.

For the local unsecured demo, the API equivalent is:

```powershell
curl.exe --fail -X POST "http://localhost:5601/api/saved_objects/_import?overwrite=true" -H "kbn-xsrf: true" --form "file=@dashboards/kibana-dashboard.ndjson"
```

Set the global time range wide enough to include the analysis `generated_at`. The saved dashboard restores a five-year range so the fixed synthetic snapshot remains visible.

The saved searches intentionally expose evidence instead of a deletion button:

- cleanup review queue;
- inactive-project evidence;
- possible duplicate pairs;
- pipeline dates with failures;
- large-storage cleanup candidates; and
- aggregate KPI snapshots.

If imports report missing references, import the full NDJSON file rather than individual lines. If fields do not appear after first indexing, refresh the data view's field list in **Stack Management → Data Views**.

### Re-index a run

Compose already exports the startup result. To create another dated run while the stack is running:

```powershell
docker compose exec analytics python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules --export-elasticsearch
```

Elasticsearch generates document IDs during each bulk request, so repeating an identical run appends duplicates. For a demonstration, clear or filter deliberately; for production, add deterministic IDs or a run identifier before relying on cross-run counts.

## Tableau

Run the batch pipeline and connect Tableau to the three files matching `reports/tableau_*.csv`. Do not physically join them: project, daily-pipeline, and cleanup-candidate files have different grains, and a join can multiply measures. The complete field dictionary and worksheet recipes are in `dashboards/tableau-export-guide.md`.

Recommended dashboard layout:

1. KPI strip: project count, inactive count, CI/CD adoption, candidate count, reclaim estimate.
2. Storage by namespace from project usage.
3. Daily pipeline volume and success/failure trend.
4. Ranked cleanup review queue, always displaying the approval flag.

## Interpretation guardrails

- Grafana and the KPI event show current aggregate signals, not project-level proof.
- Kibana can contain multiple batch runs. Filter by `@timestamp` before summing candidate documents.
- Tableau extracts are replaced on each run and represent one snapshot.
- Cleanup potential is stale artifact bytes, not guaranteed infrastructure cost savings.
- Scores prioritize review; ownership, retention, legal, dependency, and recovery checks happen outside these dashboards.
