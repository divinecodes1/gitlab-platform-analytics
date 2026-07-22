# DevSecOps pipeline

## Pipeline shape

The GitLab pipeline is defined in `.gitlab-ci.yml` and runs for merge requests, branches, tags, and manually started web pipelines.

```mermaid
flowchart LR
    L[lint] --> C[container_candidate]
    T[unit_tests]
    C --> TC[trivy_container]
    G[gitleaks]
    TF[trivy_filesystem]
    C --> P[publish_container]
    G --> P
    TF --> P
    TC --> P
    R[analytics_report]

    subgraph lint_stage[lint]
        L
    end
    subgraph test_stage[test]
        T
        C
    end
    subgraph security_stage[security]
        G
        TF
        TC
    end
    subgraph build_stage[build]
        P
    end
    subgraph report_stage[report]
        R
    end
```

GitLab stage ordering remains `lint → test → security → build → report`; `needs` also expresses the artifact/security dependencies used for publication.

## Jobs and evidence

| Job | Image/tool | What it does | Retained evidence / gate |
| --- | --- | --- | --- |
| `lint` | Python 3.12, Ruff, PyYAML | Checks imports/style, formatting, JSON/NDJSON, YAML/TOML, Kibana references, and Grafana metric contracts | Fails on violations |
| `unit_tests` | Pytest + pytest-cov | Runs the test suite and coverage | JUnit and Cobertura XML for 14 days |
| `container_candidate` | Rootless BuildKit 0.19.0 | Builds one OCI archive without Docker-in-Docker | `container-image.tar` for one day |
| `gitleaks` | Gitleaks 8.24.2 | Scans Git history with default rules plus `security/gitleaks.toml` | Redacted JSON for 30 days; findings fail the job |
| `trivy_filesystem` | Trivy 0.58.2 | Scans dependencies, secrets, and misconfiguration | JSON + CycloneDX SBOM for 30 days; high/critical fixed findings gate the JSON scan |
| `trivy_container` | Trivy 0.58.2 | Scans the exact OCI archive produced earlier | Image JSON + CycloneDX SBOM for 30 days; high/critical fixed findings gate the JSON scan |
| `publish_container` | Skopeo 1.17.0 | Copies the already-scanned OCI bytes to GitLab Registry | Runs only for default branch or tags |
| `analytics_report` | Python 3.12 | Runs `python -m src.main run --source "$ANALYTICS_SOURCE"` | Raw/processed/report artifacts for 30 days |

`security/trivy.yaml` enables vulnerability, secret, and misconfiguration scanners; ignores vulnerabilities without a fix; and uses HIGH/CRITICAL severity with exit code 1. The explicit CycloneDX commands use exit code 0 so the SBOM is retained even when the subsequent JSON gate fails.

## Why build once and scan the same bytes

The container candidate is an OCI archive created by rootless BuildKit. Trivy scans that archive, and Skopeo later copies the same archive to the registry. This avoids a privileged Docker-in-Docker daemon and prevents a second build from silently differing from the scanned artifact.

Published tags are:

- the immutable commit SHA for default-branch and tag pipelines;
- `latest` for the default branch; and
- the Git tag for tag pipelines.

Merge-request and ordinary non-default branch pipelines validate and scan but do not publish.

## Secrets and permissions

- GitLab provides `CI_REGISTRY_USER` and `CI_REGISTRY_PASSWORD` to the publish job. Do not copy them into project variables manually.
- Put a live `GITLAB_TOKEN` only in a masked, protected CI/CD variable and restrict it to pipelines that truly need live collection.
- With no token, the report job's default `ANALYTICS_SOURCE=auto` selects the synthetic dataset. This makes fork/MR validation deterministic and avoids production access.
- Keep external LLM use disabled in CI unless data handling is approved. Rule-based summaries are sufficient for report generation.
- Gitleaks reports are redacted, but security and analytics artifacts can still reveal repository metadata. Apply GitLab artifact access controls and retention appropriate to the project.

## Local equivalents

Run the Python quality gates:

```powershell
python -m pip install --requirement requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python scripts/validate_assets.py
python -m pytest --cov=src --cov-report=term-missing
```

Build the runtime image:

```powershell
docker build --tag gitlab-platform-analytics:local .
docker run --rm --read-only --tmpfs /tmp --volume "${PWD}/reports:/app/reports" gitlab-platform-analytics:local run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules
```

Use the pinned CI images or locally installed tools for Gitleaks/Trivy checks. Never weaken a gate merely to obtain a green pipeline; triage, remediate, or document a narrow policy exception through review.

## Security posture and gaps

Implemented controls include a non-root read-only runtime, dropped Compose/Kubernetes capabilities, no-new-privileges in Compose, rootless CI builds, secret scanning, filesystem and image scanning, SBOM generation, bounded report retention, and localhost-only demo ports.

Important limits remain:

- Container and scanner references are version tags, not immutable image digests.
- The local Elasticsearch/Kibana demo disables authentication and TLS.
- There is no signed-image/attestation or provenance verification step.
- There is no DAST stage because the HTTP service exposes only read-only local snapshot endpoints.
- Kubernetes deployment/promotion is not automated by this pipeline.
- Security scanning does not replace dependency review, threat modeling, or runtime monitoring.

## Cleanup governance in CI

The report job exports recommendations only. No job archives projects or erases artifacts. If cleanup automation is added later, keep discovery and execution separate, require protected-environment approval, use short-lived least-privilege credentials, accept immutable candidate IDs, support dry-run and rollback, and attach an auditable approval record.
