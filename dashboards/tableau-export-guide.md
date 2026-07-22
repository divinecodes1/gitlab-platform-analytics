# Tableau export guide and data dictionary

## Generate the extracts

From the repository root:

```powershell
python -m src.main run --source sample --as-of 2026-07-22T00:00:00Z --summary-provider rules
```

The command replaces these UTF-8 CSV files:

| File | Grain | Primary use |
| --- | --- | --- |
| `reports/tableau_project_usage.csv` | one row per project | storage, activity, CI/CD adoption, project inventory |
| `reports/tableau_pipeline_trends.csv` | one row per UTC calendar date with observed pipelines | daily reliability and volume trends |
| `reports/tableau_cleanup_candidates.csv` | one row per scored project | prioritized human review queue and reclaim estimate |

The bundled sample is fictional. With its fixed reference time the three extracts are deterministic, which makes screenshots and workbook checks repeatable.

## Connect in Tableau

1. Select **Connect → Text file** and open each CSV.
2. Keep them as three separate data sources or logical tables. Do not make a physical row-level join: their grains differ and a join can duplicate storage, pipeline, or reclaim measures.
3. Confirm the types listed below. Tableau may infer identifier columns as numeric; use string dimensions if IDs from multiple GitLab instances could overlap or become non-numeric.
4. Create an extract (`.hyper`) when publishing, or keep the text connection for a simple local demo.
5. After each analytics run, use **Data → Refresh All Extracts**.

## Project usage dictionary

`reports/tableau_project_usage.csv`

| Field | Suggested type | Meaning |
| --- | --- | --- |
| `project_id` | String dimension | GitLab project identifier |
| `project_name` | String dimension | Short project name |
| `namespace` | String dimension | Group/subgroup path or root label |
| `visibility` | String dimension | GitLab visibility value |
| `created_at` | Date & Time | Project creation timestamp in UTC |
| `last_activity_at` | Date & Time | GitLab-reported project activity timestamp; not necessarily the analyzer's latest cross-signal timestamp |
| `repository_size_mb` | Number (decimal) | Repository bytes converted to MiB and rounded to two decimals |
| `storage_size_mb` | Number (decimal) | Reported total storage, or repository plus artifact bytes when total is absent, in MiB |
| `artifact_size_mb` | Number (decimal) | Project-level reported artifact storage in MiB |
| `branch_count` | Number (whole) | Collected/reported branch count |
| `tag_count` | Number (whole) | Reported tag count |
| `commit_count` | Number (whole) | Reported/fixture commit count |
| `pipeline_count` | Number (whole) | Project-level pipeline count |
| `pipeline_success_rate` | Number (decimal) | Successful pipelines as a percentage from 0–100 |
| `has_ci` | Boolean | Analyzer result using count, last status, or last-pipeline timestamp evidence |
| `open_merge_requests` | Number (whole) | Open merge requests when available |
| `open_issues` | Number (whole) | Open issues when available |
| `inactive` | Boolean | Whether the cross-signal detector met `INACTIVITY_DAYS` |
| `days_inactive` | Number (whole) | Engine-derived age of the latest project, pipeline, or branch-head activity signal |
| `cleanup_score` | Number (whole) | 0–100 human-review priority score; zero means no emitted candidate |
| `cleanup_priority` | String dimension | Score-derived Critical, High, Medium, Low, or None |
| `recent_commit_count` | Number (whole) | Commit records collected for the project inside `COMMIT_LOOKBACK_DAYS` |

Use `days_inactive` for an inactivity-by-age view because it matches the engine's cross-signal rule. `last_activity_at` remains useful as the original GitLab project field, but can differ from that age when pipeline or branch-head activity is newer.

## Pipeline trend dictionary

`reports/tableau_pipeline_trends.csv`

| Field | Suggested type | Meaning |
| --- | --- | --- |
| `date` | Date | UTC calendar date of observed pipeline creation/activity |
| `pipeline_count` | Number (whole) | All observed pipelines on the date |
| `success_count` | Number (whole) | Pipelines whose normalized status is `success` |
| `failed_count` | Number (whole) | Pipelines whose normalized status is `failed` |
| `success_rate` | Percentage | `success_count / pipeline_count`, stored on a 0–100 scale |
| `failure_rate` | Percentage | `failed_count / pipeline_count`, stored on a 0–100 scale |
| `status_counts` | String | JSON object containing all normalized status counts for the date |

Because success/failure rates are already aggregated, use `AVG([success_rate])` only for a visual per date. For an aggregate across multiple dates, create weighted calculations:

```text
SUM([success_count]) / SUM([pipeline_count])
```

Format the result as a percentage. Canceled, skipped, running, and unknown pipelines are in `pipeline_count`, so weighted success plus failure can be below 100%.

## Cleanup candidate dictionary

`reports/tableau_cleanup_candidates.csv`

| Field | Suggested type | Meaning |
| --- | --- | --- |
| `candidate_type` | String dimension | Currently `project_cleanup_review` |
| `project_id` | String dimension | GitLab project identifier |
| `project_name` | String dimension | Short project name |
| `namespace` | String dimension | Group/subgroup path |
| `risk` | String dimension | Score-derived review priority: Critical, High, Medium, or Low |
| `cleanup_score` | Number (whole) | Transparent 0–100 review-priority score |
| `estimated_reclaim_mb` | Number (decimal) | Stale artifact bytes associated with the project, converted to MiB; not total project storage |
| `reason` | String | Semicolon-separated measured signals contributing to the candidate |
| `recommendation` | String | Semicolon-separated suggested review actions |
| `requires_approval` | Boolean | Always true; the extract never authorizes deletion or archive |

Do not sum reclaim estimates across repeated snapshots or joined rows. Within the single current candidate extract, `SUM([estimated_reclaim_mb])` is the batch estimate.

## Suggested calculated fields

Tableau percentage formatting expects a 0–1 value, while CSV rate fields are 0–100:

```text
// Pipeline Success Ratio
[success_rate] / 100
```

```text
// Project Pipeline Success Ratio
[pipeline_success_rate] / 100
```

```text
// CI/CD Adopted
[has_ci]
```

Use an explicit priority sort:

```text
CASE [risk]
WHEN 'Critical' THEN 1
WHEN 'High' THEN 2
WHEN 'Medium' THEN 3
WHEN 'Low' THEN 4
ELSE 5
END
```

## Worksheet recipes

### Storage by namespace

- Source: project usage.
- Rows: `namespace`.
- Columns: `SUM(storage_size_mb)`.
- Color: `SUM(artifact_size_mb)` or the storage measure itself.
- Tooltip: project count, repository MB, artifact MB.
- Sort descending; label units as MiB rather than marketing MB.

### Inactive project inventory

- Source: project usage.
- Filter: `inactive = True`.
- Rows: `project_name`, nested under `namespace`.
- Columns: `days_inactive` or `cleanup_score`.
- Tooltip: `last_activity_at`, open work, cleanup priority, and the cross-signal age.

### Pipeline trend

- Source: pipeline trends.
- Columns: continuous `date`.
- Rows: `SUM(pipeline_count)`.
- Add `SUM(success_count)` and `SUM(failed_count)` as Measure Values, or place the weighted success ratio on a synchronized secondary axis.

### Cleanup impact and review queue

- Source: cleanup candidates.
- Rows: `project_name`, nested under `namespace`.
- Columns: `estimated_reclaim_mb`.
- Color: `risk`, sorted by the priority calculation.
- Detail/tooltip: score, reason, recommendation.
- Put `requires_approval` visibly in the worksheet title or tooltip and filter to true.

### Developer/platform usage

The stable project extract exposes `recent_commit_count` but not developer identities. Use namespace/project activity and CI/CD adoption as platform-usage views. Aggregate monthly developer activity exists in `analysis_snapshot.json` with no published names/emails; do not imply individual productivity from incomplete commit metadata.

## Dashboard layout and filters

Use a KPI strip above storage, pipeline trend, and review-queue worksheets. Good global filters are namespace, visibility, risk, and inactive status. A source-specific filter should apply only to worksheets backed by that source; Tableau cannot safely propagate every field across these different grains.

Suggested colors:

- Critical: dark red
- High: orange
- Medium: amber
- Low: blue
- No finding / healthy context: neutral gray or green

Color communicates review urgency, never approval status.

## Publishing checklist

- Confirm the files were generated from the intended source (`sample`, `raw`, or `live`).
- Record the analysis reference time and thresholds next to the dashboard.
- Replace production identifiers in screenshots or exports when sharing externally.
- Verify numeric aggregation and that joins did not multiply rows.
- Keep `requires_approval` visible in the review queue.
- Describe 640 MB from the sample as fictional stale-artifact potential, not achieved savings.
- Refresh extracts after each batch; CSV files are snapshots, not a live connection.
