# Interview notes

## One-minute project explanation

“I built a Python platform-analytics prototype for GitLab estates. It can collect projects, pipelines, jobs/artifacts, branches, and a bounded recent-commit window through the GitLab v4 API, or replay raw and synthetic snapshots offline. The analytics layer combines inactivity, duplicate-name/metadata similarity, storage, stale-artifact, and CI/CD adoption signals into transparent review scores. It publishes JSON, CSV, Tableau extracts, Prometheus metrics, Elasticsearch events, and a Markdown executive summary. Docker Compose demonstrates Grafana, Prometheus, Elasticsearch, and Kibana; GitLab CI tests, scans, builds once with rootless BuildKit, scans the exact OCI archive, and publishes it with Skopeo. Kubernetes provides a hardened service and daily CronJob. The important control is that the product recommends only: it has no deletion path, and every candidate requires owner and policy approval.”

## Problem and outcome

Large GitLab installations accumulate unused or poorly understood resources. The hard part is not producing a list; it is combining imperfect signals without turning heuristics into destructive automation.

The implemented outcome is an auditable, reproducible review pipeline:

- read-only collection with pagination and normalized domain models;
- a fixed synthetic dataset for safe demonstrations;
- explicit rules and score components rather than a black-box decision;
- operational and business reporting through Grafana, Kibana, and Tableau;
- deterministic summaries by default, with opt-in LLM providers and safe fallback; and
- container, CI/CD, DevSecOps, and Kubernetes examples around the same CLI contract.

## Architecture talking points

Start with the source switch. `--source sample` is deterministic and offline, `raw` enables repeatable re-analysis of captured data, `live` performs collection, and `auto` chooses live only when a token exists. This separation makes tests and demos independent of GitLab availability.

The client uses the standard library, supports GitLab root or `/api/v4` URLs, URL-encodes group/project identifiers, follows `Link` and `X-Next-Page` pagination, and raises typed connection/HTTP/response errors. Collectors flatten GitLab's endpoint-specific shapes before models parse IDs, timestamps, counters, and storage consistently.

`PlatformUsageAnalyzer` composes four focused analyzers and produces one canonical result. Reporting is downstream of analysis, so the same evidence drives CSV, JSON, Prometheus, Elasticsearch, Tableau, and summary outputs. The service reads the latest persisted snapshot rather than recomputing on each request.

## Safe synthetic result

For:

```powershell
python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules
```

the fictional fixture produces:

| KPI | Result |
| --- | ---: |
| Projects analyzed | 10 |
| Inactive projects | 4 |
| Projects in possible duplicate pairs | 3 |
| Duplicate pairs | 3 |
| Large repositories/storage consumers | 2 |
| Stale artifacts | 4 |
| Projects without detected CI/CD | 2 |
| CI/CD adoption | 80% |
| Pipeline success rate | 68.75% |
| Cleanup review candidates | 7 |
| Estimated stale-artifact potential | 640 MiB |

Say “the synthetic run identified 640 MiB for review,” not “I saved 640 MB.” No storage is deleted and the estimate is artifact bytes, not realized cost savings.

## Design decisions and trade-offs

### Why a score instead of one cleanup rule?

A repository can be inactive but legally required, large but business-critical, or similar in name but intentionally separate. A transparent additive score ranks where a human should look first while preserving the underlying reasons. It is not a delete-confidence score.

### Why file-backed snapshots?

JSON and CSV keep the prototype portable, inspectable, and easy to demonstrate without infrastructure. The trade-off is weak concurrency, retention, and cross-run querying. Elasticsearch is the optional searchable sink; PostgreSQL is present only as an optional Compose profile and is not integrated yet.

### Why both Prometheus and Elasticsearch?

Prometheus is good for a small set of changing aggregate gauges and alerting on service availability. Elasticsearch is better for searching candidate evidence and inspecting individual events. Tableau consumes stable flat snapshots for stakeholder analysis. Using one tool for all three would produce worse contracts.

### Why is GenAI optional?

The recommendations must still work in CI, offline, and under data-residency restrictions. The deterministic summary guarantees availability and factual language. External providers require an explicit master switch, receive bounded evidence rather than entire raw exports, and fall back to rules on errors.

### Why build an OCI archive before publishing?

Rootless BuildKit avoids privileged Docker-in-Docker. Trivy scans the exact archive Skopeo publishes, removing the “scanned one build, shipped another” gap.

## Likely interview questions

### How is inactivity calculated?

It uses the newest project activity, pipeline activity, and branch-head commit timestamp; `created_at` is a labelled fallback. The cutoff is inclusive. Open work becomes a warning rather than silently suppressing the finding.

### How does duplicate detection avoid obvious false positives?

Names carry 70% of available weight, common copy/version suffixes are normalized, and description, namespace, and optional file-tree evidence corroborate the result. The detector also requires minimum name evidence unless both description and structure are exceptionally close. It still requires content/ownership review.

### What exactly is cleanup potential?

Only the summed size of stale, non-erased artifacts. Large repository size contributes to review priority but is not counted as reclaimable. Actual backend reclamation and financial impact are unknown until an approved action is measured.

### What happens if GitLab fields are missing?

Models normalize absent numeric values safely and the reports remain generated. That resilience creates an interpretation requirement: a zero can mean “not returned with this permission,” so the raw snapshot and token scope must be checked before acting.

### How do you prevent accidental cleanup?

The collectors and service are read-only, there is no mutation command, reports label approval requirements, summaries include the boundary, and the recommended operational design keeps execution in a separate protected workflow with immutable IDs, dry run, owner/change approval, and rollback evidence.

### How would this scale beyond a demo group?

Add incremental collection windows, concurrency with GitLab rate-limit backoff, checkpointed queues, deterministic run/document IDs, durable object/database storage, schema versioning, and per-tenant isolation. Preserve raw snapshots so new rule versions can be replayed without repeatedly calling GitLab.

### What would you monitor?

Service availability and scrape latency first; then snapshot age, collection duration, API request/error/rate-limit counts, projects successfully collected versus expected, report/index success, rule-version distribution, and candidate count changes. Candidate counts should not page operators by themselves.

### What are the most important limitations?

Metadata similarity is not content identity, GitLab statistics can lag, branch heads do not represent full commit history, external CI can look like no CI, Elasticsearch repeats append documents, and Kubernetes outputs currently use ephemeral `emptyDir`. The local Elastic stack also has security disabled and must remain loopback-only.

## Demonstration script

1. Show `data/sample/README.md` to establish that no production data is involved.
2. Run the fixed sample command and read the printed KPI object.
3. Open `reports/cleanup_report.csv`; explain one score using `docs/cleanup-rules.md`.
4. Serve the snapshot and show `/health`, `/api/v1/summary`, and `/metrics`.
5. Open Grafana to connect exported gauges to the operational view.
6. Open Kibana and filter `event_type: "cleanup_candidate"` plus `requires_owner_approval: true`.
7. Open the Tableau extract fields and explain why the three grains are not joined physically.
8. End with the approval boundary and one scaling improvement.

If the full stack is unavailable, steps 1–4 still tell a complete technical story.

## STAR framing

**Situation:** A platform team needs visibility into inactive projects, storage growth, artifacts, duplicates, and CI/CD adoption across GitLab, but data is fragmented and cleanup carries high operational risk.

**Task:** Build a portable proof of concept that converts GitLab metadata into evidence-backed optimization recommendations and multiple stakeholder views.

**Action:** Implemented a paginated API client and collectors, normalized models, composable analytics, deterministic scoring, multi-format reporting, an opt-in summary layer, a read-only metrics/API service, a full local observability stack, security-gated CI, and hardened Kubernetes manifests. Added synthetic fixtures and explicit approval controls.

**Result:** A repeatable demo produces the known KPI set above and a ranked seven-item review queue while preserving traceable reasons and never performing destructive actions. Phrase the result as prototype coverage and validated output, not production savings or enterprise scale.

## Honest future roadmap

- deterministic batch and Elasticsearch document IDs;
- incremental/rate-aware collection and explicit schema versions;
- durable Kubernetes storage or object-store delivery;
- GitLab OAuth/service-account and secret-manager integration;
- content hashes and fork/ancestry signals for duplicates;
- snapshot-age and collection-quality metrics;
- an approval-system integration that still keeps execution outside analytics; and
- authenticated/TLS production observability components.
