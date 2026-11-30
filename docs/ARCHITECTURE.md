# SCAR architecture

SCAR is a Python package (`src/scar`) with an optional Snowflake adapter, SQL scripts (`sql/`) and a
Streamlit dashboard (`streamlit/app.py`). The core runs fully offline on synthetic data.

![architecture](../figures/fig01_architecture.png)

## Modules

| Module | Responsibility | Reads ground truth? |
|---|---|---|
| `scar.synthetic.generator` | Deterministic query-level workload simulation, anomaly injection, hourly metering, counterfactual excess credits | produces it |
| `scar.ingestion.snowflake_telemetry` | Connection handling, ACCOUNT_USAGE probes, mapping to the hourly schema, loading synthetic data into Snowflake | no |
| `scar.features.build` | Observable hourly feature frame, leakage guard, duplicate removal, missing-telemetry flags, business calendar | **no** (rejects label columns) |
| `scar.detectors.core` | `Detector` interface, registry, five detectors, shared seasonal profile | no |
| `scar.explainability.rca` | Per-incident explanation, signature-based cause ranking, SHAP for Isolation Forest, stability test | no |
| `scar.remediation.engine` | Policy catalogue, governance checks, audit trail, DRY_RUN only; savings ledger | ledger only (evaluation) |
| `scar.evaluation` | Threshold calibration, incidents, metrics, pipeline + run store, benchmark | yes |
| `scar.reporting` | Markdown run reports | no |
| `scar.cli` | `scar` command | - |

## Data flow

```text
generator / ACCOUNT_USAGE
      │  metering (hourly), query history, warehouse dims, business calendar
      ▼
build_features ──(assert_no_leakage)──► observable frame F (warehouse × hour)
      │                                     split: TRAIN | VALIDATION | TEST (chronological)
      ▼
Detector.fit(F[TRAIN]) → Detector.score(F) → score s_t, expected credits E_t
      ▼
threshold τ = argmax_τ F1(VALIDATION)   (same procedure for every detector)
      ▼
flags on TEST → incidents (merge gaps ≤ 2 h) → explanations → DRY_RUN recommendations
      ▼
evaluation against ground truth (labels/episodes only here) → metrics, savings ledger
```

## Synthetic workload model

For warehouse *w* in industry *i* and workload category *c*, query arrivals per hour are
Poisson with rate λ_wt = r_c · m_w · d_c(h, dow) · (1 + g_w · day/D) · ε_day · b_t, where *d_c* is a
diurnal/weekly profile, *g_w* a linear growth rate, ε_day log-normal day noise and *b_t* a boost during
declared industry events (banking month-end close, retail promotion, healthcare benefit-enrolment
window, telecom billing run, enterprise quarter-end). Execution time scales as size^-0.6.

Billed wall time per hour is the length of the union of intervals [start, end + auto_suspend) over all
queries of the warehouse; busy time is the union of [start, end). Compute credits per hour are
(billed + busy·(clusters − 1)) / 3600 · credits_per_hour(size). AI credits are tokens / 10^6 · 2.0
(a synthetic rate). The generator first simulates the clean workload, injects episodes, and simulates
again; per-hour **excess credits** = observed − counterfactual.

Injected anomaly causes: `RUNAWAY_QUERY`, `QUERY_INEFFICIENCY`, `WAREHOUSE_OVERSIZING`,
`IDLE_CONSUMPTION`, `RETRY_STORM`, `CONCURRENCY_SPIKE`, `WORKLOAD_GROWTH`, `AI_INFERENCE_SURGE`.
Non-anomalous labels: `NORMAL`, `LEGITIMATE_EVENT`. Missing telemetry: random metering gaps plus
short outages (credits unknown, query history kept).

The `alternative` profile changes the diurnal shape (two peaks), weekend factor, noise level,
execution-time tail (Pareto mixture), warehouse size distribution, auto-suspend settings, event boosts
and episode durations (×1.5). It is used only as a held-out generator.

## Detectors

Notation: x_t is hourly credits on one warehouse; for driver *d*, x'_{d,t} = log(1 + x_{d,t}/s_{w,d}),
where s_{w,d} is the median of the non-zero TRAIN values. The **seasonal profile** stores
m_{w,d}(h, e) = median of x'_d on TRAIN for hour-of-day *h* and weekend flag *e*, and
σ_{w,d} = max(1.4826 · MAD(x'_d − m), 0.15). The robust z-score is z_{d,t} = (x'_{d,t} − m)/σ.

Drivers: credits, rate (credits/h at size), idle fraction, queued seconds, clusters, failed queries,
mean and max execution time, GB per query, AI tokens, query count.

1. **Static threshold** — s_t = x_t / P95_w(TRAIN). Mirrors a budget-style alert.
2. **Rolling median/MAD** — s_t = (x_t − med_{t−168..t−1}) / (1.4826 MAD + 0.05·|med| + 0.01), causal.
3. **Seasonal** — s_t = z_{credits,t} from the seasonal profile.
4. **Isolation Forest** — scikit-learn `IsolationForest(n_estimators=200, max_samples=512,
   random_state=0)` on all driver z-scores plus hour-of-day sin/cos, weekend and declared-event flags,
   fitted on TRAIN; s_t = −score_samples.
5. **CAHD (Context-Aware Hybrid Detector)**
   - context: during declared events only, z^adj_c = z_c − β_w · max(z_nq, 0), where β_w is the TRAIN
     OLS slope of z_credits on z_nq clipped to [0, 1.5];
   - cost and materiality gate: c_t = max(z^adj_c, 0) · 1[x_t − E_t ≥ 0.1 credits];
   - structural evidence: S_t = min(max_{d ∈ structural} max(z_d, 0), 8);
   - score: s_t = max(c_t + 0.25 · S_t · 1[c_t > 0], EWMA_{α=0.15}(c)_t).

   Hyper-parameters (λ = 0.25, cap 8, α = 0.15, δ = 0.1) were set a priori; δ was added after inspecting
   VALIDATION false positives on the development seed (42). See LIMITATIONS.md.

All detectors return NaN when metering is missing, so unknown cost never alarms.

**Threshold calibration.** For every detector τ maximises hour-level F1 over the VALIDATION split
(candidates: score quantiles 0.50–0.999). Incidents are runs of flagged TEST hours on one warehouse,
merged across gaps ≤ 2 h.

## Explanations and root-cause ranking

For an incident window W, cause *k* gets evidence e_k = Σ_d w_{k,d} · mean_{t∈W} max(z_{d,t}, 0) with fixed
signatures (e.g. `WAREHOUSE_OVERSIZING`: rate; `IDLE_CONSUMPTION`: idle; `QUERY_INEFFICIENCY`:
½ exec_mean + ½ GB/query; `CONCURRENCY_SPIKE`: ½ queue + ½ clusters). Shares e_k/Σe are reported as
**evidence shares, not probabilities**. The same ranker is applied to every detector's incidents, so RCA
accuracy differences mostly reflect *which* incidents each detector finds. For Isolation Forest, SHAP
TreeExplainer values (sign flipped so positive = more anomalous) are mapped through the same signatures
as an alternative ranking.

Each explanation contains: anomaly ID, observed and expected credits, score (labelled uncalibrated),
top-3 causes, feature contributions, supporting evidence (sizes, auto-suspend, query counts, failures,
queueing, declared-event hours), evidence query IDs (synthetic `SYN-…` IDs offline), missing-evidence
indicators and a limitations statement.

**Stability**: metrics are perturbed by multiplicative log-normal noise (σ = 0.03, 5 repetitions) with the
fitted profile held fixed; we report top-1 agreement and top-3 Jaccard.

## Remediation

Eight policies map causes to actions (right-size, auto-suspend, query optimisation, statement timeout,
retry-storm control, concurrency management, scheduling/budget, AI budget). Each has a risk level,
approval requirement, declared-event block and minimum evidence share. Status is one of
`AUTO_APPROVED_DRY_RUN`, `PENDING_APPROVAL`, `BLOCKED_CONTEXT`, `BLOCKED_DEPENDENCY`, `NEEDS_REVIEW`
(weak or missing evidence, or incidents shorter than 2 h). SQL is rendered for review, never executed;
`engine.execute()` always raises `UnauthorizedRemediationError`.

**Simulated savings (corrected defect D3).** A recommendation contributes only if it is actionable, its
incident overlaps an episode, and its action is correct for that episode's cause. Savable hours run
from (first flagged hour + approval latency) to episode end. All savable (warehouse, hour) keys from all
recommendations go into one set; savings = effectiveness (0.8) × Σ excess over that set. Fragmented or
overlapping incidents therefore cannot count an hour twice. The naive sum is kept only as a diagnostic
(`naive_sum_credits_DO_NOT_REPORT`).

## Snowflake-connected mode

`sql/setup` creates `SCAR_RESEARCH_DB` (schemas `RESEARCH`, `GROUND_TRUTH`, `TELEMETRY`) and an X-Small
warehouse `SCAR_RESEARCH_WH` with `AUTO_SUSPEND = 60`. `sql/telemetry` defines hourly views over
QUERY_HISTORY, WAREHOUSE_METERING_HISTORY, QUERY_ATTRIBUTION_HISTORY, WAREHOUSE_LOAD_HISTORY,
TASK_HISTORY and WAREHOUSE_EVENTS_HISTORY. `sql/validation` holds data contracts.
`scripts/snowflake_research_run.py` runs them and records every Snowflake query ID.
