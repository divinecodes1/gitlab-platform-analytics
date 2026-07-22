# Architecture

## Purpose and boundary

GitLab Platform Analytics and Cleanup Automation is a read-only analytics pipeline. It collects or loads GitLab-shaped metadata, normalizes that data, scores review candidates, and publishes reports and observability views. It does **not** call any archive, delete, artifact-erase, or repository-mutation endpoint. Every cleanup result is evidence for a human decision.

The repository includes a fictional dataset in `data/sample/`. Use it for demonstrations without sending production data to GitLab, Elasticsearch, or an LLM:

```powershell
python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules
```

## Logical data flow

```mermaid
flowchart LR
    subgraph Sources[Input modes]
        GL[GitLab REST API v4]
        RAW[data/raw/*.json]
        SAMPLE[data/sample/*.json<br/>synthetic fixtures]
    end

    subgraph Collection[Collection and normalization]
        CLIENT[GitLabClient<br/>auth, pagination, error handling]
        COLLECT[Project, pipeline, artifact,<br/>branch and recent-commit collectors]
        MODELS[Project / Pipeline /<br/>Artifact / Branch models]
    end

    subgraph Analysis[Analytics and review rules]
        INACTIVE[Inactivity detector]
        DUPLICATE[Duplicate detector]
        STORAGE[Storage and artifact analyzer]
        CICD[CI/CD usage analyzer]
        PLATFORM[PlatformUsageAnalyzer<br/>KPIs + cleanup score]
    end

    subgraph Outputs[Report outputs]
        SNAPSHOT[analysis_snapshot.json<br/>latest_analysis.json]
        FLAT[CSV + Tableau CSV]
        SUMMARY[Markdown executive summary]
        PROM[Prometheus exposition]
        ELASTIC[Elasticsearch documents]
    end

    subgraph Consumers[Consumers]
        API[Read-only HTTP service<br/>/health /metrics /api/v1/summary]
        GRAFANA[Prometheus + Grafana]
        KIBANA[Elasticsearch + Kibana]
        TABLEAU[Tableau]
        REVIEW[Owner / platform review]
    end

    GL --> CLIENT --> COLLECT --> RAW
    RAW --> MODELS
    SAMPLE --> MODELS
    MODELS --> INACTIVE
    MODELS --> DUPLICATE
    MODELS --> STORAGE
    MODELS --> CICD
    INACTIVE --> PLATFORM
    DUPLICATE --> PLATFORM
    STORAGE --> PLATFORM
    CICD --> PLATFORM
    PLATFORM --> SNAPSHOT
    PLATFORM --> FLAT
    PLATFORM --> SUMMARY
    PLATFORM --> PROM
    PLATFORM --> ELASTIC
    SNAPSHOT --> API
    PROM --> API --> GRAFANA
    ELASTIC --> KIBANA
    FLAT --> TABLEAU
    SUMMARY --> REVIEW
    KIBANA --> REVIEW
    TABLEAU --> REVIEW
```

## Execution paths

`src.main` exposes three commands:

| Command | Reads | Writes or serves | Intended use |
| --- | --- | --- | --- |
| `collect` | Live GitLab REST API | `data/raw/projects.json`, `pipelines.json`, `artifacts.json`, `branches.json`, `commits.json` | Capture a reusable raw snapshot |
| `run` | `sample`, `raw`, `live`, or `auto` | Processed snapshot and report bundle | Batch analytics and dashboard refresh |
| `serve` | Existing `reports/analysis_snapshot.json` and `metrics.prom` | HTTP on port 8080 | Health, aggregate summary, and Prometheus scrape target |

`--source auto` selects `live` when `GITLAB_TOKEN` is non-empty and `sample` otherwise. `--source raw` never calls GitLab. `--source sample` is the safest repeatable demo.

For live collection the client requests all pages at up to 100 records per page. When `GITLAB_GROUP_ID` is set, project discovery uses the group-projects endpoint with subgroups included. With a token and no group, discovery is restricted to membership projects. Tokenless live collection is rejected unless a group is supplied, preventing an unbounded public-project query. The workflow then queries pipelines, jobs/artifacts, branch heads, and commits inside `COMMIT_LOOKBACK_DAYS` per project. This fan-out is simple and auditable, but API cost grows with project count.

## Batch sequence

```mermaid
sequenceDiagram
    autonumber
    participant Runner as CLI / CronJob
    participant Source as GitLab or JSON source
    participant Engine as Analytics engine
    participant Reports as Report directory
    participant ES as Elasticsearch (optional)
    participant Human as Platform/owner reviewer

    Runner->>Source: Read project, pipeline, artifact, branch, and recent-commit metadata
    Source-->>Runner: Normalized records
    Runner->>Engine: Analyze at UTC reference time
    Engine-->>Runner: KPIs, findings, scores, reasons
    Runner->>Reports: Atomically write snapshot, CSV, NDJSON, metrics, summary
    opt --export-elasticsearch and ELASTICSEARCH_URL
        Runner->>ES: Bulk index dated analytics documents
        ES-->>Runner: Per-document result
    end
    Reports-->>Human: Review evidence and recommendations
    Note over Human: Approval is external to this application
```

## Data products

| Product | Location | Contract |
| --- | --- | --- |
| Raw snapshot | `data/raw/*.json` | Normalized arrays captured from live GitLab |
| Processed snapshot | `data/processed/latest_analysis.json` | Full analyzer result before summary metadata is added |
| Report snapshot | `reports/analysis_snapshot.json` | Full dashboard/report document |
| Review CSV | `reports/cleanup_report.csv` | Ranked candidate details; no executable actions |
| Operational CSV | `reports/platform_usage_report.csv`, `pipeline_trends_report.csv` | Project and daily CI/CD analysis |
| Tableau extracts | `reports/tableau_*.csv` | Stable flat schemas documented in `dashboards/tableau-export-guide.md` |
| Prometheus | `reports/metrics.prom` and `/metrics` | Aggregate KPI gauges plus inactivity-age and per-namespace storage series |
| Elasticsearch | `reports/elasticsearch_export.ndjson` | One JSON document per line; optionally indexed into `gitlab-platform-analytics-YYYY.MM.DD` |
| Executive summaries | `reports/executive_summary.md`, `executive_summary.html` | Markdown is rule/LLM summarized; HTML is a dashboard-style report; external providers are opt-in and fall back safely |

Report files are replaced atomically where the reporter supports it. The HTTP service is intentionally read-only and adds `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

## Runtime topology

```mermaid
flowchart TB
    subgraph Compose[Docker Compose network: analytics]
        APP[analytics :8080]
        ES[elasticsearch :9200]
        KB[kibana :5601]
        PR[prometheus :9090]
        GF[grafana :3000]
        PG[(postgres :5432<br/>optional profile)]

        APP -->|/metrics every 15s| PR
        PR --> GF
        APP -. optional bulk export .-> ES
        ES --> KB
    end

    HOST[Host browser / API client]
    HOST -->|localhost-bound ports| APP
    HOST --> ES
    HOST --> KB
    HOST --> PR
    HOST --> GF
    HOST -. optional .-> PG
```

Compose persists Elasticsearch, Prometheus, Grafana, and optional PostgreSQL in named volumes; raw data and reports are bind-mounted from the repository. PostgreSQL is infrastructure-only in the current implementation—the Python pipeline does not write to it.

The Kubernetes Deployment runs an init container once to create its first snapshot, then starts the read-only service. The CronJob runs daily at 02:00 UTC. Current manifests use `emptyDir`, so Deployment and CronJob outputs are ephemeral and are not shared with each other. Configure an external Elasticsearch destination and/or replace `emptyDir` with approved persistent storage before treating Kubernetes output as durable.

## Trust and safety boundaries

- GitLab credentials enter through environment variables or a Kubernetes Secret; they are never written to reports intentionally.
- Use a least-privilege, read-only GitLab token. The application makes GET requests during collection.
- External LLM traffic is disabled unless `ENABLE_EXTERNAL_LLM=true`. Evidence is bounded to aggregate KPIs and at most 20 findings per category; the deterministic rules summary remains the default.
- Elasticsearch security is disabled in the local Compose demo and all published ports bind to `127.0.0.1`. Do not expose that stack as a production deployment.
- Cleanup score means “review priority,” not confidence that deletion is safe. Estimated reclaimable storage includes stale artifact bytes only.
- A separate, authenticated change workflow must verify ownership, retention, legal hold, backup/recovery, and approval before any archive or deletion.

## Deliberate limitations

- Batch snapshots are point-in-time. Prometheus supplies history only while it retains repeated scrapes.
- Duplicate detection is metadata/file-tree heuristic matching, not content hashing.
- Pipeline collection is unbounded by date in the main workflow; large installations should add collection windows and rate-limit controls.
- The Elasticsearch export contains analytics events, not application runtime/error logs.
- Inactivity scoring uses explicit 90/180/365-day bands; changing the detection threshold does not change those score bands.
