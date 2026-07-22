# Cleanup rules and approval policy

## What a finding means

This project is a discovery and prioritization tool. A cleanup candidate means “collect evidence and ask an accountable human to review it.” It never means “safe to delete.” The implementation has no GitLab mutation step and every Tableau cleanup row sets `requires_approval=true`.

The analysis reference time is UTC. Pass `--as-of` for repeatable comparisons; otherwise the current UTC time is used. Threshold comparisons are inclusive.

## Inactive projects

For each project, the detector finds the latest timestamp among:

- project `last_activity_at`;
- the latest project or collected pipeline activity; and
- the latest project or branch-head commit timestamp.

If no activity exists, `created_at` is used as a clearly labelled fallback. A project is inactive when this latest known activity is at least `INACTIVITY_DAYS` old (90 by default).

| Days since latest activity | Inactivity finding risk |
| ---: | --- |
| 90–179 | Low |
| 180–364 | Medium |
| 365+ | High |
| Unknown or below threshold | No inactive finding |

Open issues and merge requests do not suppress a finding in the platform workflow. They are emitted as warnings and change the recommendation to require ownership/open-work confirmation. This deliberately preserves visibility without pretending that old activity outweighs active obligations.

## Possible duplicate repositories

The detector compares every distinct project pair. It normalizes punctuation and common trailing copy/version markers such as `old`, `backup`, `copy`, `archive`, `legacy`, `test`, and `v2`.

Available signals are weighted and then re-normalized when optional evidence is missing:

| Signal | Maximum configured weight | Notes |
| --- | ---: | --- |
| Project-name similarity | 70% | Maximum of raw and normalized-name similarity |
| Description similarity | 12% | Included only when both descriptions are non-empty |
| Namespace similarity | 10% | Exact match scores 1.0; otherwise fuzzy similarity |
| Repository file-tree Jaccard similarity | 8% | Included only when both fixtures expose file paths |

A recognized copy/version suffix adds up to 0.04 to the score. A pair is returned when its final score meets `DUPLICATE_THRESHOLD` (82% by default) and either name similarity is at least 60% or both description similarity is at least 90% and structure similarity is at least 80%.

This is deliberately heuristic. Similar names may represent environments, forks, mirrors, regulated snapshots, or distinct products. Review commit ancestry, owners, default branches, protected refs, release consumers, and deployment dependencies before consolidation.

## Large storage consumers

A project is flagged when either of these values meets `LARGE_REPOSITORY_MB` (500 MB by default):

- repository bytes; or
- total storage bytes.

When GitLab does not report total storage, the analyzer uses repository bytes plus reported artifact bytes. A large-project finding recommends inspection of history, LFS objects, and retention; it does not count the entire repository as reclaimable.

## Stale artifacts

An artifact is stale when it has not already been erased and either:

- its retention timestamp has passed; or
- its age meets `STALE_ARTIFACT_DAYS` (30 by default).

A missing expiration timestamp is recorded as a reason, but it does not make a recent artifact stale by itself. `storage_cleanup_potential_mb` is the sum of bytes of stale artifact records only. It is an estimate pending owner/policy validation and may differ from storage GitLab can actually reclaim.

Independently, a non-erased artifact is “large” at `LARGE_ARTIFACT_MB` (100 MiB by default), and a project is artifact-heavy at `EXCESSIVE_ARTIFACT_STORAGE_MB` (500 MiB by default). A non-erased artifact with no expiration timestamp is a retention-policy issue. These inventory KPIs prompt retention review; they do not add score points unless the artifact is stale under the rule above.

## CI/CD usage

A project has CI/CD when any pipeline count, last-pipeline status, or last-pipeline timestamp is present. Projects without those signals are review candidates. The analyzer also labels CI stale when its last pipeline is at least 90 days old, although stale CI does not add a separate cleanup-score component.

The top-level success and failure rates divide observed successful/failed pipelines by all observed pipelines. Canceled, skipped, running, and other statuses can therefore keep success plus failure below 100%. Separate completed-pipeline rates exist inside the detailed `cicd` result but are not exported as the headline Prometheus gauge.

## Cleanup score

The score is transparent, additive, capped at 100, and used only for ordering human review:

| Component | Points |
| --- | ---: |
| Inactive 90–179 days | 20 |
| Inactive 180–364 days | 30 |
| Inactive 365+ days | 40 |
| Inactive with no usable age (supported API case) | 15 |
| Appears in a duplicate pair | 20 |
| Large repository or total-storage consumer | 15 |
| Has any stale artifact bytes | 8 |
| Additional stale volume | +1 per complete 250 MiB, up to +7 |
| No detected CI/CD | 10 |
| Already archived | 10 |

Only projects scoring above zero become cleanup candidates.

| Total score | Review priority |
| ---: | --- |
| 75–100 | Critical |
| 55–74 | High |
| 30–54 | Medium |
| 1–29 | Low |
| 0 | Not emitted as a candidate |

Priority reflects accumulated signals, not deletion confidence. For example, a large active repository can score 15 and be entirely legitimate.

## Required human approval workflow

Use the generated record as the beginning of a ticket or change request:

1. Confirm the project and artifact identifiers against the current GitLab state; snapshots can be stale.
2. Identify the accountable owner and technical/service consumers.
3. Review open issues, merge requests, protected refs, packages, releases, deployments, runners, webhooks, mirrors, and downstream dependencies.
4. Check organizational retention, audit, legal-hold, regulatory, and data-classification requirements.
5. Define a reversible action, backup/export location, recovery test, and rollback window.
6. Record owner plus platform/change approval in the system of record.
7. Perform the action through a separate authenticated workflow with least privilege.
8. Re-run analytics and attach before/after evidence without exposing secrets or private content.

Never base deletion on score alone. If ownership is unknown, evidence conflicts, timestamps are missing, or legal/retention status is unclear, stop and retain the resource.

## Synthetic reference result

With the bundled fictional dataset and `--as-of 2026-07-22T00:00:00Z`, the engine produces 7 review candidates and estimates 640 MB of stale artifact bytes. These values prove that each analysis path is exercised; they are not production savings or a cleanup authorization.

## Known sources of uncertainty

- GitLab fields vary by edition, version, endpoint, and token permissions.
- Branch collection observes branch heads, not every commit in history.
- Repository statistics may lag or be absent.
- Duplicate metadata can be correlated without content equivalence.
- Artifact metadata may not reflect deduplication or backend reclamation behavior.
- A project with no detected pipeline may use an external CI platform.
- A current owner decision always outranks a historical batch score.
