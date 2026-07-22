# Project completion checklist

Use this as an evidence checklist, not a marketing checklist. `[x]` means the repository contains the implementation or asset; runtime items remain unchecked until they have been executed in the target environment.

## Core analytics

- [x] Paginated GitLab v4 client with typed HTTP/connection/response errors.
- [x] Project, pipeline, artifact/job, branch, and bounded recent-commit collectors.
- [x] Normalized Project, Pipeline, Artifact, and Branch models.
- [x] `sample`, `raw`, `live`, and token-sensitive `auto` source modes.
- [x] Synthetic data covering active/inactive, duplicates, large storage, stale artifacts, missing CI, and failures.
- [x] Fixed `--as-of` option for repeatable age calculations.
- [x] Inactivity detector using project, pipeline, and branch-head activity.
- [x] Weighted duplicate-repository heuristic with explainable components.
- [x] Storage and stale-artifact analysis.
- [x] CI/CD adoption, status, reliability, activity, and daily trend analysis.
- [x] Transparent cleanup scoring and priority bands.
- [x] Candidate records explicitly require owner/human approval.
- [x] No archive, delete, or artifact-erase execution path.

## Reports and service

- [x] Full analysis JSON and processed latest snapshot.
- [x] Cleanup, platform usage, and pipeline trend CSV reports.
- [x] Stable Tableau project, daily pipeline, and cleanup schemas.
- [x] Rule-based Markdown executive summary and standalone HTML report.
- [x] Opt-in Ollama and OpenAI summary providers with deterministic fallback.
- [x] Plain analytics-event NDJSON plus optional Elasticsearch bulk sink.
- [x] Prometheus text exposition using aggregate gauges plus labeled inactivity and namespace series.
- [x] Read-only `/health`, `/metrics`, and `/api/v1/summary` endpoints.
- [ ] Validate a live run against an approved non-production GitLab group.
- [ ] Verify raw field completeness under the chosen token permissions.

## Testing and code quality

- [x] Unit tests cover client/config, collectors, models, analyzers, reporting, GenAI fallback, and service behavior.
- [x] Ruff lint/format configuration.
- [x] Pytest coverage and GitLab JUnit/Cobertura report configuration.
- [x] Local release-candidate evidence: 45 tests passed, 85% coverage, Ruff lint/format passed, 24-panel/20-metric dashboard contract validated, and `/health` plus `/metrics` returned HTTP 200.
- [ ] Record a successful merge-request pipeline for the release commit.

## Docker and local observability

- [x] Multi-stage non-root Dockerfile with read-only-compatible runtime.
- [x] Compose services for analytics, Elasticsearch, Kibana, Prometheus, and Grafana.
- [x] Optional PostgreSQL profile clearly marked as not yet used by Python.
- [x] Loopback-only published ports and persistent named observability volumes.
- [x] Docker secrets for GitLab/OpenAI/Grafana/PostgreSQL credentials.
- [x] Prometheus scrape and availability/latency alert rules.
- [x] Provisioned Prometheus data source and Grafana dashboard asset.
- [x] Kibana data view, saved searches, and review dashboard asset.
- [ ] Run `docker compose config` and archive successful validation output.
- [ ] Complete an end-to-end Compose smoke test on the target workstation.
- [ ] Capture redacted Grafana and Kibana screenshots from the synthetic run.

## Tableau

- [x] Three generated CSV contracts with a field-by-field data dictionary.
- [x] Suggested storage, inactivity, pipeline, and cleanup-review worksheets.
- [x] Aggregation and different-grain join warnings.
- [ ] Build and save a Tableau workbook against synthetic CSV files.
- [ ] Capture a redacted Tableau dashboard screenshot.

## DevSecOps

- [x] Stages: lint, test, security, build, report.
- [x] Ruff and Pytest jobs.
- [x] Rootless BuildKit OCI candidate.
- [x] Gitleaks history scan with redacted JSON evidence.
- [x] Trivy filesystem/image scans and CycloneDX SBOMs.
- [x] Publication of the already-scanned archive through Skopeo.
- [x] Default-branch/tag-only registry publication rules.
- [x] Synthetic report generation when CI has no GitLab token.
- [ ] Review scanner findings and document any narrow approved exceptions.
- [ ] Consider immutable digest pinning, signing, and provenance attestations.

## Kubernetes

- [x] Restricted namespace, ConfigMap, Secret template, Deployment, Service, and daily CronJob.
- [x] Non-root security context, dropped capabilities, read-only root filesystem, probes, and resource limits.
- [x] Deployment init analysis so the service starts with a snapshot.
- [x] CronJob scheduled at 02:00 UTC with `Forbid` concurrency.
- [ ] Replace all placeholder registry image names with an immutable release reference.
- [ ] Create real secrets through the target secret manager; do not apply committed values.
- [ ] Choose and configure an external Elasticsearch endpoint if indexing is required.
- [ ] Replace `emptyDir` with approved durable output storage or an external report sink.
- [ ] Validate manifests against the target cluster/version and Pod Security policy.
- [ ] Run one manual CronJob and verify delivered outputs before enabling the schedule.

## Documentation and governance

- [x] Architecture and data-flow diagrams.
- [x] Local, Docker Compose, live GitLab, and Kubernetes setup instructions.
- [x] Rule formulas, thresholds, uncertainty, and score documentation.
- [x] Grafana, Kibana, and Tableau setup/interpretation guides.
- [x] DevSecOps pipeline explanation.
- [x] Interview narrative and honest limitations.
- [x] Synthetic-data labels and fixed demo result.
- [x] Approval workflow covering ownership, dependencies, retention/legal hold, recovery, and change record.
- [ ] Obtain platform/security review before processing production metadata.
- [ ] Define report classification, access controls, retention, and disposal.

## Resume/public-demo gate

Do not describe the project as production-deployed or claim achieved savings. Before presenting it as completed work:

- [ ] All local lint and tests pass on the final commit.
- [ ] The final GitLab pipeline is green, including security jobs.
- [ ] Container and Compose smoke tests pass.
- [ ] Grafana, Kibana, and Tableau screenshots show only synthetic/redacted data.
- [ ] A reviewer can reproduce the fixed sample KPIs from the documented command.
- [ ] The repository contains no credentials, private URLs, production identifiers, or sensitive reports.
- [ ] Any live GitLab test was explicitly authorized and used read-only least privilege.
- [ ] Claims distinguish “potential/review candidate” from completed archive, deletion, or financial savings.

## Suggested release evidence

Attach or link these artifacts to a release/checkpoint:

- test/lint and CI pipeline URLs;
- image digest plus Trivy/Gitleaks/SBOM artifacts;
- fixed sample CLI output and `executive_summary.md`;
- dashboard screenshots with the analysis timestamp and thresholds visible;
- `docker compose config` and target-cluster manifest validation;
- a short decision log for any changed cleanup threshold; and
- approval that any public screenshots/data are synthetic or safely redacted.
