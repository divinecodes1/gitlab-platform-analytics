# Setup guide

## Prerequisites

Choose the smallest runtime needed for the task:

- Python 3.11 or newer for local analysis and tests.
- Docker Engine with Compose v2 for the full local observability stack.
- Optional: a GitLab token with read-only API access for live collection.
- Optional: `kubectl` plus a cluster for the manifests in `k8s/`.

Run commands from the repository root. Never commit `.env`, a real token, report data from a private GitLab instance, or Kubernetes Secret values.

## Fastest safe demo

The bundled records are synthetic. This command does not need a token or network connection:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --requirement requirements-dev.txt
python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules
python -m pytest
```

On a POSIX shell, activate with `source .venv/bin/activate`. The fixed `--as-of` value makes age-based findings reproducible. Expected headline values for the current fixture are 10 projects, 4 inactive projects, 3 duplicate-candidate projects, 2 large repositories, 4 stale artifacts, 2 projects without CI/CD, 7 cleanup review candidates, and 640 MB of potential artifact cleanup. These are fictional demonstration results.

Generated files appear in `data/processed/` and `reports/`. To inspect the read-only service after a run:

```powershell
python -m src.main serve --host 127.0.0.1 --port 8080
```

Then open or query:

- `http://127.0.0.1:8080/health`
- `http://127.0.0.1:8080/metrics`
- `http://127.0.0.1:8080/api/v1/summary`

`/health` returns HTTP 503 until `reports/analysis_snapshot.json` exists.

## Input modes

| Mode | Selection | Behavior |
| --- | --- | --- |
| `sample` | `--source sample` | Loads the fictional files in `SAMPLE_DATA_DIR` |
| `raw` | `--source raw` | Loads a previously collected snapshot from `RAW_DATA_DIR` |
| `live` | `--source live` | Calls GitLab and overwrites the five normalized raw JSON files |
| `auto` | Default | Chooses `live` when `GITLAB_TOKEN` is non-empty; otherwise chooses `sample` |

Raw and sample directories require `projects.json`. Missing `pipelines.json`, `artifacts.json`, `branches.json`, or `commits.json` are treated as empty arrays. A file may be a JSON array or an object whose `items` or `data` property contains the array.

Useful commands:

```powershell
# Capture normalized GitLab data without running analytics.
python -m src.main collect

# Analyze the captured files without contacting GitLab again.
python -m src.main run --source raw --summary-provider rules

# Emit structured logs for a log collector.
python -m src.main --json-logs run --source sample
```

## Environment configuration

Copy the example and edit it locally:

```powershell
Copy-Item .env.example .env
```

The CLI safely loads simple `KEY=value` records from `.env` by default without overriding variables already present in the process. Shell expansion and command substitution are not evaluated. Select another file with the global option `python -m src.main --env-file path/to/file run ...`. Docker Compose also reads `.env` for interpolation.

| Variable | Code default | Purpose |
| --- | --- | --- |
| `GITLAB_URL` | `https://gitlab.com` | GitLab root URL or full `/api/v4` URL |
| `GITLAB_TOKEN` | empty | Private token sent as `PRIVATE-TOKEN`; its presence makes `auto` choose live mode |
| `GITLAB_GROUP_ID` | empty | Numeric ID or group path; includes subgroups when set |
| `REQUEST_TIMEOUT_SECONDS` | `30` | GitLab, Elasticsearch, and LLM HTTP timeout |
| `SAMPLE_DATA_DIR` | `data/sample` | Synthetic/input fixture directory |
| `RAW_DATA_DIR` | `data/raw` | Live collection or raw replay directory |
| `PROCESSED_DATA_DIR` | `data/processed` | Latest full analysis destination |
| `OUTPUT_DIR` | `reports` | CSV, JSON, summary, NDJSON, and metrics destination |
| `LOG_LEVEL` | `INFO` | Python log threshold |
| `INACTIVITY_DAYS` | `90` | Inclusive inactivity cutoff |
| `LARGE_REPOSITORY_MB` | `500` | Inclusive repository/total-storage review threshold |
| `STALE_ARTIFACT_DAYS` | `30` | Inclusive artifact-age review threshold |
| `DUPLICATE_THRESHOLD` | `82` | Pair similarity threshold from 1–100 |
| `COMMIT_LOOKBACK_DAYS` | `90` | Live commit-collection window used for recent activity metrics |
| `LARGE_ARTIFACT_MB` | `100` | Inclusive large-artifact review threshold |
| `EXCESSIVE_ARTIFACT_STORAGE_MB` | `500` | Inclusive project artifact-heavy threshold |
| `ELASTICSEARCH_URL` | empty | Elasticsearch HTTP endpoint; used only with `--export-elasticsearch` |
| `ELASTICSEARCH_INDEX_PREFIX` | `gitlab-platform-analytics` | Prefix for daily indexes |
| `ENABLE_EXTERNAL_LLM` | `false` | Master switch for Ollama/OpenAI network calls |
| `OLLAMA_URL` | empty | Ollama base URL |
| `OLLAMA_MODEL` | `llama3.2` | Ollama model name |
| `OPENAI_API_KEY` | empty | OpenAI credential |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Responses API base URL |
| `OPENAI_MODEL` | `gpt-5.6-luna` | Configured OpenAI model name |

All numeric thresholds must be positive integers. HTTP endpoints must be absolute `http` or `https` URLs.

## Live GitLab collection

Create a read-only token appropriate to your GitLab installation (normally `read_api`), scope it to the smallest practical user/group, and expose it only to the process. In PowerShell:

```powershell
$env:GITLAB_URL = 'https://gitlab.example.com'
$env:GITLAB_GROUP_ID = 'platform/team'
$env:GITLAB_TOKEN = '<read-only-token>'
python -m src.main run --source live --summary-provider rules
```

The main workflow performs read requests for group or membership projects with statistics, each project's pipelines, project jobs and artifact metadata, repository branches, and recent commits. It does not fetch artifact content. With a token and no group, discovery uses `membership=true`. Without a token, live mode requires `GITLAB_GROUP_ID`; otherwise it fails before making an unbounded public-project query. Set a group for the most bounded first run.

Statistics and endpoints remain permission-dependent. Missing optional values normalize to zero or empty values, so validate the raw snapshot before interpreting “zero storage” or “no CI” as a fact.

## Summary providers

`--summary-provider rules` is deterministic and has no external data transfer. Even if `--summary-provider openai` or `ollama` is supplied, external access remains disabled until `ENABLE_EXTERNAL_LLM=true`. Provider errors fall back to rules and record `rules-fallback` in the snapshot.

```powershell
# Local Ollama example; explicitly opt in.
$env:ENABLE_EXTERNAL_LLM = 'true'
$env:OLLAMA_URL = 'http://127.0.0.1:11434'
python -m src.main run --source raw --summary-provider ollama
```

Review organizational data-handling requirements before enabling any model provider.

## Docker Compose stack

1. Copy `.env.example` to `.env`.
2. Leave `GITLAB_TOKEN=` blank for a synthetic demo, or supply a read-only token and optional group for live mode.
3. Set a strong `GRAFANA_ADMIN_PASSWORD`. Set `POSTGRES_PASSWORD` only if using the optional profile.
4. Start the stack:

```powershell
docker compose up --build --detach
docker compose ps
```

The analytics container first runs `run --source auto --export-elasticsearch`, then serves on port 8080. GitLab and OpenAI values are mounted as Docker secrets rather than ordinary container environment values. Local endpoints are bound to loopback:

| Service | URL | Notes |
| --- | --- | --- |
| Analytics | `http://localhost:8080` | Read-only service |
| Elasticsearch | `http://localhost:9200` | Local demo has security disabled |
| Kibana | `http://localhost:5601` | Import the saved objects after indexing data |
| Prometheus | `http://localhost:9090` | Scrapes analytics every 15 seconds |
| Grafana | `http://localhost:3000` | Dashboard is file-provisioned |
| PostgreSQL | `localhost:5432` | Optional infrastructure; not used by Python yet |

The initial Compose batch indexes automatically. Start the optional database with `docker compose --profile postgres up --build --detach`. To index another analytics run after the stack is healthy:

```powershell
docker compose exec analytics python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules --export-elasticsearch
```

Stop containers with `docker compose down`. Named observability volumes remain unless deliberately removed.

## Kubernetes

Replace both placeholder image references in `k8s/deployment.yaml` and the one in `k8s/cronjob.yaml`, then create the namespace and configuration:

```powershell
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/secret.example.yaml
kubectl apply -f k8s/service.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/cronjob.yaml
kubectl -n gitlab-analytics get deploy,pods,service,cronjob
```

`secret.example.yaml` contains empty placeholders and is safe only as a template. Prefer creating `gitlab-analytics-secrets` through a secret manager or protected CI variables. The Deployment init container generates the initial report before probes evaluate `/health`. Port-forward the service with:

```powershell
kubectl -n gitlab-analytics port-forward service/gitlab-platform-analytics 8080:8080
```

The current `emptyDir` volumes are ephemeral. A CronJob pod's reports disappear with that pod and are not shared with the Deployment. Add a supported persistent volume/object-store sink or configure external Elasticsearch before production scheduling.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `auto` unexpectedly calls GitLab | Clear `GITLAB_TOKEN` and `GITLAB_TOKEN_FILE`; any non-empty resolved token selects live mode |
| `/health` returns 503 | Run analysis first and verify `OUTPUT_DIR/analysis_snapshot.json` |
| Grafana says “No data” | Confirm analytics is healthy, Prometheus target is UP, and the selected time range includes a scrape |
| Kibana dashboard is empty | Run with `--export-elasticsearch`, then set a time range containing `generated_at` |
| External summary still uses rules | Set `ENABLE_EXTERNAL_LLM=true` and the selected provider URL/key |
| Live values appear as zero | Inspect `data/raw/*.json` and token permissions; absent GitLab fields normalize safely |
| Kubernetes reports disappear | Replace `emptyDir`; the bundled manifests do not provide durable report storage |
