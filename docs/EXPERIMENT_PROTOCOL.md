# Experiment protocol

## Questions
1. How do five detectors compare on identical held-out synthetic data (hour- and event-level)?
2. Does performance transfer to a differently parameterised generator (`alternative`)?
3. Which CAHD components matter (ablation)?
4. How sensitive are results to threshold choice, anomaly magnitude and telemetry gaps?
5. How accurate and stable are root-cause rankings, and how correct are governed recommendations?
6. What are runtime and scaling characteristics?

## Data
- 90 days × 20 warehouses per seed (~160k queries, 43,200 warehouse-hours, 50 episodes).
- Seeds 42–51 for both generators (20 datasets). Seed 42 is the **development seed** (see below).
- Chronological split: TRAIN days 0–54, VALIDATION 54–68, TEST 68–90. Detectors fit on TRAIN (which
  contains unlabelled anomalies, as in practice). Thresholds are calibrated on VALIDATION. All reported
  metrics are on TEST.

## Fairness rules
- Every detector receives the same observable frame and the same threshold calibration procedure.
- Baselines use standard parameters fixed before evaluation (P95; 168 h window; hour-of-day × weekend
  profile; IF 200 trees / 512 samples). They were **not** tuned on TEST. CAHD hyper-parameters were set a
  priori, except the materiality gate δ = 0.1, which was added after inspecting VALIDATION false
  positives of seed 42. The TEST split of seed 42 was viewed once during development (before δ and the
  2-hour persistence governance rule were added). Seeds 43–51 and all `alternative` data were not
  inspected before the final benchmark.
- The ablation includes a "gates only" variant (seasonal z + cost/materiality gate, without context,
  structural evidence or EWMA), so the share of CAHD's gain due to the gates is visible.

## Metrics
- Hour-level: precision, recall, F1, PR-AUC (average precision of the raw score), FPR; hours with
  missing metering are excluded and counted (`n_unscored`).
- Event-level: episode recall (episode has ≥ 1 flagged TEST hour), incident precision (incident overlaps
  an episode), event F1, detection delay (first flagged hour − episode start, detected episodes only).
- Legitimate-event flag rate: share of declared-event TEST hours flagged.
- RCA top-1/top-3 accuracy over incidents matched to an episode (incident-weighted and cause-balanced);
  SHAP-based RCA for Isolation Forest.
- Explanation stability: top-1 agreement and top-3 Jaccard under 3 % multiplicative noise (CAHD).
- Remediation: action accuracy (correct action for true positives; withheld action for false
  positives), actionable precision, status distribution.
- Simulated savings: de-duplicated ledger (ARCHITECTURE.md), as % of TEST-overlapping injected excess.
- Overhead: fit, score and explain seconds; scalability over 10–80 warehouses and 90–365 days.

## Statistics
Means over seeds with 95 % percentile-bootstrap CIs (2,000 resamples). Paired per-seed differences
(CAHD − baseline) with bootstrap CIs and win/tie/loss counts. With n = 10 seeds the CIs are wide; no
significance claims beyond these intervals are made.

## Recorded provenance
Per run: config + hash, dataset hashes (6 tables), git commit, UTC timestamp, Python/platform,
runtime. Per benchmark: `run_registry.csv`, `benchmark_manifest.json`. Snowflake runs: every query ID
in the private Snowflake integration records.
