# SCAR: Snowflake Cost Anomaly and Remediation Framework

SCAR is research software for detecting cost anomalies in cloud data warehouses, explaining them
and recommending governed remediation. It targets Snowflake but runs fully offline on a deterministic
synthetic benchmark. You do not need a Snowflake account to install SCAR, evaluate it or extend it.

> **Status:** v0.1.0 development branch, not peer reviewed. All detection results are on **synthetic**
> data, and all credits and "savings" are **simulated**, not Snowflake billing. Remediation is
> **DRY_RUN only**: SCAR never executes SQL against warehouses. The proposed Apache-2.0 license is
> pending IP review (see `NOTICE`).

## Why

Snowflake cost moves with warehouse size, auto-suspend idle time, query efficiency, retries,
concurrency scaling and AI inference. Budget alerts tell you *that* spend moved. They do not tell you
*why*, and they do not separate real anomalies from planned business peaks such as a month-end close or
a retail promotion. Researchers also lack open, labelled cost-anomaly benchmarks with known causes.
SCAR provides four things:

1. a labelled, reproducible synthetic benchmark built at query level (5 industries, 8 anomaly causes,
   legitimate events, telemetry gaps, counterfactual excess credits);
2. a pluggable detector interface with four standard baselines and a context-aware hybrid detector;
3. per-incident explanations with ranked causes, evidence, query IDs and missing-evidence flags;
4. a policy-governed, auditable, dry-run remediation engine with de-duplicated simulated savings.

## Install and run

```bash
pip install -e ".[explain,dashboard]"
scar generate-data --days 90 --warehouses 20 --seed 42
scar detect --config config.yml                # prints RUN_ID
scar explain --run-id RUN_ID
scar remediate --run-id RUN_ID --dry-run
scar report --run-id RUN_ID
scar benchmark --seeds 42,43,44,45,46,47,48,49,50,51
python -m streamlit run streamlit/app.py --server.port 8000
```
More detail: [QUICKSTART](docs/QUICKSTART.md) · [INSTALLATION](docs/INSTALLATION.md) ·
[CONFIGURATION](docs/CONFIGURATION.md).

## Results (synthetic benchmark, TEST split, mean over 10 seeds, 95% bootstrap CI)

Each seed has 90 days, 20 warehouses, ~161k queries and 50 anomaly episodes (7–18 overlap the 22-day
TEST split). Thresholds are calibrated on VALIDATION for every detector in the same way.

| Generator | Detector | Hour F1 | PR-AUC | Episode recall | Incident precision | Legit-event flag rate | RCA top-1 |
|---|---|---|---|---|---|---|---|
| primary | Static threshold | 0.332 [0.286, 0.373] | 0.361 | 0.804 | 0.204 | 0.217 | 0.760 |
| primary | Rolling MAD | 0.276 [0.232, 0.319] | 0.296 | 0.811 | 0.144 | 0.267 | 0.751 |
| primary | Seasonal | 0.395 [0.329, 0.457] | 0.421 | 0.951 | 0.175 | 0.283 | 0.649 |
| primary | Isolation Forest | 0.279 [0.229, 0.322] | 0.214 | 0.915 | 0.076 | 0.517 | 0.496 |
| primary | **CAHD** | **0.483 [0.430, 0.532]** | **0.539** | **0.979** | 0.180 | **0.009** | 0.599 |
| alternative (held out) | Static threshold | 0.393 [0.350, 0.440] | 0.408 | 0.719 | **0.250** | 0.237 | 0.818 |
| alternative | Rolling MAD | 0.275 [0.229, 0.332] | 0.292 | 0.716 | 0.163 | 0.301 | 0.823 |
| alternative | Seasonal | 0.406 [0.363, 0.450] | 0.430 | 0.884 | 0.187 | 0.275 | 0.744 |
| alternative | Isolation Forest | 0.387 [0.343, 0.429] | 0.291 | 0.971 | 0.109 | 0.634 | 0.543 |
| alternative | **CAHD** | **0.521 [0.479, 0.565]** | **0.576** | **0.978** | 0.205 | **0.023** | 0.677 |

What the results support and what they do not:
- CAHD had higher hour-level F1 and PR-AUC than every baseline in 9–10 of 10 paired seeds on both
  generators, and it rarely flagged declared business events (0.9% and 2.3% of event hours).
- CAHD did **not** improve incident precision over the static or seasonal baselines. Incident precision
  was low for **all** detectors (0.08–0.25): most alarms do not overlap an injected episode.
- Root-cause top-1 accuracy was **higher for the static, rolling-MAD and seasonal baselines**
  (0.65–0.82) than for CAHD (0.60–0.68). Isolation Forest scored lowest (0.50–0.54). The RCA ranker is
  shared, so baselines that only catch large, obvious incidents look better. On CAHD's incidents, RCA
  top-1 was 0% for concurrency spikes on both generators and low for workload growth (0.29–0.40) and,
  on the alternative generator, runaway queries (0.10).
- Simulated, de-duplicated savings were similar across detectors (41–55% of injected TEST excess). The
  naive per-incident sum, which was the old defect D3, would have overstated savings by 1.1–2.5×.

Full tables, ablation, sensitivity and scalability: [RESULTS_AND_DISCUSSION](docs/RESULTS_AND_DISCUSSION.md).
Threats to validity: [LIMITATIONS](docs/LIMITATIONS.md). These are results on the authors' own
simulator, and seed 42 was the development seed.

## Architecture

![architecture](figures/fig01_architecture.png)

`src/scar`: `synthetic` (generator) → `features` (leakage-guarded hourly frame) → `detectors`
(static, rolling MAD, seasonal, Isolation Forest, CAHD) → `explainability` (signature RCA, SHAP) →
`remediation` (policies, governance, audit, savings ledger) → `evaluation` (pipeline, run store,
metrics, benchmark) → `reporting`; `ingestion` for Snowflake. See [ARCHITECTURE](docs/ARCHITECTURE.md)
for the mathematical definitions.

## Snowflake-connected mode

`sql/` contains idempotent setup and teardown (`SCAR_RESEARCH_DB`, X-Small `SCAR_RESEARCH_WH`,
`AUTO_SUSPEND = 60`), hourly views over six ACCOUNT_USAGE views, and data contracts.
`scripts/snowflake_research_run.py` loads a synthetic dataset, checks the contracts, verifies SQL/Python
parity and probes telemetry, and logs every Snowflake query ID in the private integration logs. In this
project's run, all 7 contracts passed, the SQL baseline matched Python to 8.9e-16, and all 6 telemetry
views were readable.

## Repository map

| Path | Content |
|---|---|
| `src/scar/` | Python package |
| `sql/` | Snowflake setup, telemetry, validation SQL |
| `tests/` | unit, regression, integration, security, install tests (101 tests; [TEST_RESULTS](docs/TEST_RESULTS.md)) |
| `results/benchmark/` | benchmark CSVs and manifests (actual execution artifacts) |
| `figures/` | PNG/SVG figures with JSON provenance sidecars |
| `streamlit/app.py` | research dashboard |
| `docs/` | documentation; [RELEASE_READINESS](docs/RELEASE_READINESS.md) |
| `manuscript/` | SoftwareX manuscript draft (not submitted) |
| `experiments/` | execution log, test logs, benchmark console log |

## Citing

See `CITATION.cff` (author metadata to be confirmed). No publication has been accepted.
