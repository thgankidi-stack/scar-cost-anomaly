# Limitations and threats to validity

## Construct validity
- **Synthetic data only for evaluation.** All detection, RCA and remediation results come from a
  simulator written by the same authors as the detectors. No labelled real-world cost anomalies were
  available. The research Snowflake account had about 1.94 actual credits in the 14-day telemetry
  window, far too little for any meaningful real-data evaluation.
- **Mechanism–driver alignment.** Each injected cause changes a quantity that one of the explanation
  drivers measures directly (size → rate, auto-suspend → idle, retries → failed queries). That favours
  signature-based RCA and CAHD's structural term. Real incidents often have mixed or unobserved causes.
- **Simplified billing.** Interval-union wall-clock billing ignores the 60-second minimum per resume,
  cloud-services credits and their daily adjustment, Gen1/Gen2 warehouse differences, query
  acceleration, serverless features, storage and real AI pricing. Credits and savings are synthetic.
- **Labels.** Every hour of an episode is labelled anomalous, even hours where excess is close to
  zero (for example quiet night hours during a WORKLOAD_GROWTH ramp). This caps hour-level recall for
  all methods.
- **Scores and evidence shares** are uncalibrated. They are not probabilities.

## Internal validity
- **Development seed.** Seed 42 was used during development. Its TEST split was viewed once. The CAHD
  materiality gate (δ = 0.1) and the 2-hour persistence governance rule were added after looking at
  seed-42 VALIDATION/TEST outputs. Seed 42 is included in the 10-seed means. Per-seed values are in
  `results/benchmark/per_seed_metrics.csv`, so readers can drop it.
- **Asymmetric design effort.** CAHD was designed by the authors with knowledge of the simulator.
  Baselines use standard parameters and were not tuned beyond VALIDATION threshold calibration. A tuned
  Isolation Forest, per-warehouse models, STL/Prophet-style seasonal models or Snowflake's native
  `SNOWFLAKE.ML.ANOMALY_DETECTION` might perform better and were not evaluated.
- **Threshold calibration** maximises hour-level F1 on a 14-day VALIDATION window that holds roughly
  8–12 episodes per seed, so thresholds are noisy.
- **Shared RCA ranker.** The same signature ranker explains every detector's incidents, so RCA
  differences mainly show which incidents a detector finds. Baselines that flag only large, obvious
  incidents get higher RCA top-1 accuracy.

## External validity
- One simulator family (two profiles), 20 warehouses, 90 days and 10 seeds per profile. The
  `alternative` profile changes shapes and noise but keeps the same causal mechanisms, so it tests
  robustness, not true out-of-distribution generalisation.
- Industry scenarios are stylised calendar effects. They are not derived from real healthcare,
  retail, banking or telecom workloads.

## Conclusion validity
- With 10 seeds, the bootstrap CIs are wide. Paired win/loss counts are reported, but no hypothesis
  test is presented as confirmatory.
- **Incident precision is low (about 0.1–0.2) for all detectors**, including CAHD. Most TEST
  incidents do not overlap an injected episode. In practice, an operator would need extra filtering
  (persistence, minimum excess, deduplication by warehouse) before paging.
- Mean detection delay is driven by slow-onset causes (workload growth, oversizing ramps) and is many
  hours.

## Software limitations
- The Snowflake mode collects and maps telemetry and loads synthetic data. It does not yet run
  detectors on the account's real telemetry on a schedule, and it has no stored procedure or task
  deployment.
- `QUERY_ATTRIBUTION_HISTORY` is probed but not used in features. It excludes idle time and can lag
  for hours.
- The SQL script splitter does not support `;` inside string literals.
- Remediation is DRY_RUN only. No action was executed, and no post-action verification against real
  metering was done.
- Simulated approvals only (fixed latencies of 1 h and 4 h); no human-in-the-loop study.
- No user study of explanation usefulness.
- **No novelty claim** is made for CAHD. It combines standard robust statistics (seasonal median/MAD
  z-scores, EWMA, gating), and no systematic literature review was carried out.
