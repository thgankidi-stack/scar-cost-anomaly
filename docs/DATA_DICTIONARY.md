# Data dictionary

All synthetic values are **simulated**. Credits are not Snowflake billing records.

## Observable tables (detector inputs)

### `warehouses` (dimension)
| Column | Type | Description |
|---|---|---|
| warehouse_id | str | `WH001`… |
| warehouse_name | str | Synthetic name `SYN_<IND>_<CAT>_WHnnn` |
| industry | str | HEALTHCARE_PBM, RETAIL_ECOMMERCE, BANKING_FINANCE, TELECOM, ENTERPRISE_DATA_ENG |
| workload_category | str | ETL, BI, INGESTION, AI_INFERENCE |
| base_size / base_size_idx | str / int | Configured size (XSMALL…XLARGE) |
| auto_suspend_s | int | Configured auto-suspend |
| max_clusters | int | 3 for BI, else 1 |
| rate_mult, growth | float | Generator parameters (workload scale, linear growth over the horizon) |
| environment | str | PROD / DEV (used by governance) |
| owner_team | str | Synthetic owner |

### `query_history` (one row per synthetic query)
| Column | Description |
|---|---|
| query_id | `SYN-<P|A><seed>-<n>`; synthetic, never a Snowflake query ID |
| warehouse_id, industry, workload_category | |
| hour, start_time | Hour index since the synthetic start (2026-01-05) and timestamp |
| warehouse_size | Size in effect when the query ran |
| exec_s | Execution seconds (after size speed-up) |
| gb_scanned | GB scanned |
| ai_tokens | Tokens (AI_INFERENCE only) |
| status | SUCCESS / FAILED |
| is_retry | Retry of a failed query |
| query_kind | WORKLOAD, RUNAWAY, KEEPALIVE_PROBE, RETRY |

### `warehouse_metering` (one row per warehouse-hour; complete grid)
| Column | Description |
|---|---|
| credits | compute + AI credits (NaN when `metering_missing`) |
| compute_credits, ai_credits | Components |
| busy_s, idle_s | Union of query intervals; billed minus busy |
| queued_s, clusters_used | Queueing seconds and clusters used |
| n_queries, n_failed, n_retries | Counts |
| exec_mean_s, exec_max_s, gb_scanned, ai_tokens | Aggregates |
| warehouse_size, size_credits_per_hour, auto_suspend_s | Configuration in effect |
| metering_missing | Telemetry gap (credits unknown) |

### `business_calendar`
Declared legitimate events: warehouse_id, industry, event_name, start_hour, end_hour, declared.

### Feature frame (`features.parquet`)
`warehouse_id, hour, start_time, split` + context (`industry, workload_category, hour_of_day,
day_of_week, is_weekend, declared_event, metering_missing, warehouse_size, auto_suspend_s`) + metric
columns above. `assert_no_leakage` rejects `is_anomaly, label, episode_id, excess_credits, cause`.

## Ground truth (evaluation only; `ground_truth/`)
| Table | Columns |
|---|---|
| `labels` | warehouse_id, hour, is_anomaly, label (cause / NORMAL / LEGITIMATE_EVENT), episode_id, excess_credits |
| `episodes` | episode_id, warehouse_id, cause, start_hour, end_hour, intensity, excess_credits |

## Run artifacts (`<output_dir>/<run_id>/`)
`manifest.json` (config, hashes, git commit, timestamps), `metrics.json`, `features.parquet`,
`scores.parquet` (`<detector>_score|_expected|_flag`), `incidents_<det>.csv`,
`explanations_<det>.json`, `recommendations_<det>.csv`, `audit_<det>.jsonl`, `REPORT.md`.

## Snowflake objects
`SCAR_RESEARCH_DB.RESEARCH.SYN_*` mirror the tables above with a `RUN_TAG` column;
`GROUND_TRUTH.SYN_EPISODES|SYN_LABELS`; `RESEARCH.V_DETECTOR_INPUT` (no label columns);
`TELEMETRY.V_HOURLY_*` views over ACCOUNT_USAGE.
