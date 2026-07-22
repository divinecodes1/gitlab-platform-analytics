# GitLab Platform Analytics and Cleanup Automation

Python-based analytics and automation for GitLab resource optimization, CI/CD usage reporting, dashboards, and human-reviewed cleanup recommendations.

The project collects GitLab project, pipeline, artifact, branch, and recent commit metadata; detects inactive or duplicate repositories and stale artifacts; calculates platform KPIs; and publishes CSV/JSON/Markdown/HTML, Prometheus, Elasticsearch, Grafana, Kibana, and Tableau-ready outputs. It runs locally with synthetic data, against a live GitLab group, in Docker Compose, or as a Kubernetes CronJob.

> Safety boundary: this application discovers and ranks review candidates. It never archives or deletes GitLab resources. Every recommendation requires owner and policy approval.

## What it demonstrates

- GitLab REST API collection with pagination, encoded project paths, token authentication, typed errors, and offline-testable transport
- Python analytics for inactivity, storage, stale artifacts, duplicate repositories, CI/CD adoption, pipeline health, and usage trends
- Transparent 0–100 cleanup scoring with recorded evidence and an explicit approval flag
- CSV, JSON, Markdown, HTML, Elasticsearch NDJSON, Prometheus, and Tableau-ready reporting
- Grafana operational dashboard and Kibana saved-object assets
- Dockerized execution with Elasticsearch, Kibana, Prometheus, Grafana, and an optional PostgreSQL profile
- Kubernetes Deployment and scheduled CronJob with restricted security contexts
- GitLab CI/CD stages for linting, tests, Gitleaks, Trivy, daemonless image build, publish, and report artifacts
- Optional Ollama or OpenAI summaries with a deterministic rule-based fallback

## Verified offline demo

The included fictional dataset exercises every major path. Using the fixed demo date `2026-07-22T00:00:00Z` produces:

| KPI | Result |
| --- | ---: |
| Projects analyzed | 10 |
| Inactive project candidates | 4 |
| Projects in possible duplicate pairs | 3 |
| Large repositories | 2 |
| Large artifacts | 2 |
| Artifact-retention issues | 2 |
| Stale artifacts | 4 |
| Projects without detected CI/CD | 2 |
| Pipeline success rate | 68.75% |
| Commit records in the 90-day demo window | 10 |
| Active developers (aggregate only) | 5 |
| Estimated artifact cleanup potential | 640 MB |
| Ranked project-review candidates | 7 |

These are synthetic findings, not claims about a real GitLab installation.

## Architecture

```mermaid
flowchart LR
    GL[GitLab REST API<br/>or synthetic JSON] --> C[Python collectors]
    C --> M[Typed domain models]
    M --> A[Analytics and rules engine]
    A --> R[Reports<br/>CSV · JSON · Markdown]
    A --> P[Prometheus metrics]
    A --> E[Elasticsearch documents]
    A --> T[Tableau-ready CSV]
    A --> G[Rule / Ollama / OpenAI summary]
    P --> GF[Grafana]
    E --> KB[Kibana]
    K8S[Kubernetes CronJob] -. schedules .-> C
    CI[GitLab CI/CD] -. tests and scans .-> C
```

The detailed data flow, trust boundaries, and deployment view are in [docs/architecture.md](docs/architecture.md).

## Quick start

Python 3.11 or newer is required. The core runtime uses the standard library; `rapidfuzz` is an optional faster similarity backend.

```bash
python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules
```

Generated files appear in `reports/`, including:

- `analysis_snapshot.json`
- `cleanup_report.csv`
- `platform_usage_report.csv`
- `pipeline_trends_report.csv`
- `executive_summary.md`
- `executive_summary.html`
- `metrics.prom`
- `elasticsearch_export.ndjson`
- `tableau_project_usage.csv`
- `tableau_pipeline_trends.csv`
- `tableau_cleanup_candidates.csv`

Serve the latest aggregate snapshot and Prometheus metrics:

```bash
python -m src.main serve --host 127.0.0.1 --port 8080
```

Then use `http://127.0.0.1:8080/health`, `/metrics`, or `/api/v1/summary`. The service is deliberately read-only and does not expose raw project details.

## Analyze a live GitLab group

Copy `.env.example` to `.env` and set at least:

```dotenv
GITLAB_URL=https://gitlab.com
GITLAB_TOKEN=replace-with-a-read-only-token
GITLAB_GROUP_ID=your-group-id-or-path
```

Run the full collection and analysis:

```bash
python -m src.main run --source live
```

Or separate collection from repeatable analysis:

```bash
python -m src.main collect
python -m src.main run --source raw
```

Use a token with only the read access needed for the target group. Raw snapshots and reports can contain private project names and operational metadata; keep them out of source control and apply the same access controls as the GitLab group.

## Docker and dashboards

Copy the template, then set local secret values. Docker Compose reads them without committing them:

```bash
cp .env.example .env
export GRAFANA_ADMIN_PASSWORD='replace-me'
export POSTGRES_PASSWORD='replace-me'
docker compose up --build
```

On PowerShell:

```powershell
Copy-Item .env.example .env
$env:GRAFANA_ADMIN_PASSWORD = 'replace-me'
$env:POSTGRES_PASSWORD = 'replace-me'
docker compose up --build
```

Default local endpoints are:

| Service | URL |
| --- | --- |
| Analytics | `http://127.0.0.1:8080` |
| Grafana | `http://127.0.0.1:3000` |
| Prometheus | `http://127.0.0.1:9090` |
| Kibana | `http://127.0.0.1:5601` |
| Elasticsearch | `http://127.0.0.1:9200` |

Grafana is provisioned automatically from `dashboards/grafana-dashboard.json`. To populate Elasticsearch during a direct run, set `ELASTICSEARCH_URL` and add `--export-elasticsearch`; then import `dashboards/kibana-dashboard.ndjson` in Kibana. Tableau consumes the three `reports/tableau_*.csv` files. See [docs/dashboard-guide.md](docs/dashboard-guide.md).

The PostgreSQL service is optional and starts only with `docker compose --profile postgres up`; it is available for future historical warehouse persistence and is not required by the current snapshot pipeline.

## Kubernetes schedule

The manifests under `k8s/` include a namespace, configuration, example Secret, read-only service Deployment, Service, and scheduled analytics CronJob.

```bash
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml
# Create a real Secret through your secret manager; do not apply example values.
kubectl apply -f k8s/cronjob.yaml
```

Replace the placeholder image reference and connect a persistent volume or external object store before production use. The complete procedure is in [docs/setup-guide.md](docs/setup-guide.md).

## GenAI summaries

Rule-based summaries are the default and always work offline. LLM calls require both an explicit provider configuration and `ENABLE_EXTERNAL_LLM=true`.

Ollama example:

```dotenv
ENABLE_EXTERNAL_LLM=true
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=llama3.2
```

OpenAI example:

```dotenv
ENABLE_EXTERNAL_LLM=true
OPENAI_API_KEY=replace-me
OPENAI_MODEL=gpt-5.6-luna
```

```bash
python -m src.main run --source sample --summary-provider ollama
# or: --summary-provider openai
```

Only bounded KPI and candidate evidence is sent to the selected provider. Provider failures fall back to a deterministic summary. Review data classification and organizational policy before sending private repository metadata to any model endpoint.

## Cleanup rules

The rules engine evaluates:

- activity age against configurable 90/180/365-day review bands
- latest project, branch/commit, and pipeline evidence
- open issues and merge requests as warnings—not deletion signals
- repository and total storage thresholds
- artifact age and expiration state
- normalized names, descriptions, namespaces, and optional file-tree similarity
- CI/CD presence, staleness, success/failure rates, and recent usage

Scoring is intentionally explainable: every candidate includes its component breakdown, reasons, recommendations, storage estimate, and `requires_owner_approval=true`. See [docs/cleanup-rules.md](docs/cleanup-rules.md).

## Tests and quality checks

```bash
python -m unittest discover -s tests -p "test_*.py" -v
python -m pytest --cov=src --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
python scripts/validate_assets.py
```

The standard-library collector/client suite can run without installing development packages. The full pytest and Ruff checks use `requirements-dev.txt` and also run in GitLab CI.

Current local verification: 45 tests passed with 85% line coverage; Ruff lint/format, asset validation, the fixed sample batch, and read-only service smoke checks passed.

## Repository map

```text
src/
  collectors/       GitLab project, pipeline, artifact, branch/commit collection
  analytics/        inactivity, duplicate, storage, CI/CD, and platform analysis
  reporting/        CSV, JSON, Tableau, Prometheus, and Elasticsearch outputs
  genai/            deterministic, Ollama, and OpenAI summaries
  main.py           collect/run/serve CLI
dashboards/          Grafana and Kibana import assets
data/sample/         fictional GitLab-shaped demo records
docs/                architecture, setup, rules, dashboards, CI/CD, interview notes
k8s/                 Deployment, Service, ConfigMap, Secret example, CronJob
monitoring/          Prometheus rules and Grafana provisioning
security/            Gitleaks and Trivy policy
tests/               client, collector, model, analytics, and reporting tests
```

## Scope and limitations

- The application recommends cleanup; it intentionally has no mutation or auto-delete endpoint.
- Duplicate detection is heuristic. A high score is evidence for review, not proof of duplication.
- GitLab visibility and API fields depend on token permissions and GitLab edition/version.
- Live artifact enumeration can be API-intensive in large groups; schedule it carefully and monitor rate limits.
- Tableau assets are portable CSV datasets and a documented workbook recipe, not a proprietary `.twb` file.
- PostgreSQL is provisioned as an optional extension point; the implemented persistence paths are files and Elasticsearch.

## Further documentation

- [Architecture](docs/architecture.md)
- [Setup guide](docs/setup-guide.md)
- [Dashboard guide](docs/dashboard-guide.md)
- [Cleanup rules](docs/cleanup-rules.md)
- [DevSecOps pipeline](docs/devsecops-pipeline.md)
- [Interview notes](docs/interview-notes.md)
- [Delivery checklist](docs/project-checklist.md)

## License

MIT
