# Results and discussion

> All numbers come from `scar benchmark --seeds 42,...,51 --generators primary,alternative`
> (`results/benchmark/`, console log `experiments/benchmark_console.log`). Data, credits and savings are
> **synthetic and simulated**. CIs are 95 % percentile-bootstrap intervals over 10 seeds. Seed 42 was
> the development seed (see EXPERIMENT_PROTOCOL.md); `results/benchmark/excluding_seed42.txt` shows that
> excluding it does not change any conclusion below.

## Benchmark scale

20 datasets (10 seeds × 2 generators): 147,619–169,205 synthetic queries each (mean 161,438),
43,200 warehouse-hours, 50 anomaly episodes, 7–18 of them overlapping the 22-day TEST split.

## 1. Detection (TEST split)

**primary generator**

| Detector | Precision | Recall | F1 | PR-AUC | FPR | Episode recall | Incident precision | Delay (h) | Legit-event flag rate |
|---|---|---|---|---|---|---|---|---|---|
| static_threshold | 0.430 [0.324, 0.545] | 0.330 [0.254, 0.407] | 0.332 [0.286, 0.373] | 0.361 [0.297, 0.404] | 0.040 | 0.804 [0.690, 0.913] | 0.204 [0.130, 0.298] | 16.3 | 0.217 |
| rolling_mad | 0.300 [0.210, 0.389] | 0.334 [0.258, 0.419] | 0.276 [0.232, 0.319] | 0.296 [0.234, 0.349] | 0.088 | 0.811 [0.705, 0.909] | 0.144 [0.097, 0.205] | 15.9 | 0.267 |
| seasonal | 0.424 [0.325, 0.510] | 0.413 [0.338, 0.487] | 0.395 [0.329, 0.457] | 0.421 [0.337, 0.486] | 0.050 | 0.951 [0.902, 0.993] | 0.175 [0.127, 0.222] | 13.9 | 0.283 |
| isolation_forest | 0.235 [0.181, 0.287] | 0.415 [0.317, 0.528] | 0.279 [0.229, 0.322] | 0.214 [0.166, 0.255] | 0.119 | 0.915 [0.849, 0.971] | 0.076 [0.058, 0.096] | 15.5 | 0.517 |
| cahd | 0.530 [0.449, 0.607] | 0.480 [0.399, 0.560] | 0.483 [0.430, 0.532] | 0.539 [0.466, 0.595] | 0.041 | 0.979 [0.945, 1.000] | 0.180 [0.131, 0.232] | 14.8 | 0.009 |

**alternative generator**

| Detector | Precision | Recall | F1 | PR-AUC | FPR | Episode recall | Incident precision | Delay (h) | Legit-event flag rate |
|---|---|---|---|---|---|---|---|---|---|
| static_threshold | 0.508 [0.405, 0.609] | 0.379 [0.294, 0.470] | 0.393 [0.350, 0.440] | 0.408 [0.358, 0.459] | 0.067 | 0.719 [0.598, 0.831] | 0.250 [0.157, 0.356] | 19.5 | 0.237 |
| rolling_mad | 0.321 [0.223, 0.436] | 0.302 [0.242, 0.354] | 0.275 [0.229, 0.332] | 0.292 [0.242, 0.345] | 0.108 | 0.716 [0.565, 0.843] | 0.163 [0.107, 0.235] | 20.5 | 0.301 |
| seasonal | 0.456 [0.377, 0.539] | 0.395 [0.342, 0.442] | 0.406 [0.363, 0.450] | 0.430 [0.387, 0.474] | 0.059 | 0.884 [0.809, 0.948] | 0.187 [0.133, 0.252] | 19.9 | 0.275 |
| isolation_forest | 0.327 [0.275, 0.381] | 0.495 [0.440, 0.544] | 0.387 [0.343, 0.429] | 0.291 [0.252, 0.335] | 0.123 | 0.971 [0.947, 0.992] | 0.109 [0.095, 0.122] | 17.1 | 0.634 |
| cahd | 0.590 [0.522, 0.663] | 0.487 [0.426, 0.544] | 0.521 [0.479, 0.565] | 0.576 [0.526, 0.624] | 0.040 | 0.978 [0.955, 1.000] | 0.205 [0.153, 0.259] | 18.8 | 0.023 |

Paired per-seed comparison, CAHD − baseline: wins/ties/losses over 10 seeds.

|                                     | episode_recall   | f1     | incident_precision   | pr_auc   | rca_top1   |
|:------------------------------------|:-----------------|:-------|:---------------------|:---------|:-----------|
| ('alternative', 'isolation_forest') | 3/5/2            | 10/0/0 | 9/0/1                | 10/0/0   | 7/0/3      |
| ('alternative', 'rolling_mad')      | 9/0/1            | 10/0/0 | 7/0/3                | 10/0/0   | 0/0/10     |
| ('alternative', 'seasonal')         | 6/4/0            | 10/0/0 | 4/0/6                | 10/0/0   | 1/0/9      |
| ('alternative', 'static_threshold') | 9/0/1            | 9/0/1  | 4/0/6                | 10/0/0   | 0/0/10     |
| ('primary', 'isolation_forest')     | 6/4/0            | 10/0/0 | 10/0/0               | 10/0/0   | 8/0/2      |
| ('primary', 'rolling_mad')          | 8/2/0            | 10/0/0 | 8/0/2                | 10/0/0   | 0/0/10     |
| ('primary', 'seasonal')             | 2/8/0            | 9/0/1  | 5/0/5                | 10/0/0   | 3/0/7      |
| ('primary', 'static_threshold')     | 7/2/1            | 10/0/0 | 6/0/4                | 10/0/0   | 1/0/9      |

Mean paired differences [95 % CI]:

|                                     | episode_recall        | f1                   | incident_precision     | pr_auc               | rca_top1                |
|:------------------------------------|:----------------------|:---------------------|:-----------------------|:---------------------|:------------------------|
| ('alternative', 'isolation_forest') | 0.007 [-0.023, 0.038] | 0.134 [0.097, 0.178] | 0.096 [0.053, 0.146]   | 0.285 [0.25, 0.318]  | 0.134 [0.049, 0.221]    |
| ('alternative', 'rolling_mad')      | 0.262 [0.136, 0.403]  | 0.246 [0.211, 0.278] | 0.042 [0.004, 0.077]   | 0.284 [0.246, 0.324] | -0.146 [-0.199, -0.092] |
| ('alternative', 'seasonal')         | 0.093 [0.036, 0.168]  | 0.115 [0.095, 0.133] | 0.017 [-0.009, 0.046]  | 0.146 [0.133, 0.16]  | -0.067 [-0.108, -0.016] |
| ('alternative', 'static_threshold') | 0.259 [0.143, 0.373]  | 0.128 [0.082, 0.173] | -0.045 [-0.126, 0.031] | 0.168 [0.126, 0.208] | -0.141 [-0.203, -0.082] |
| ('primary', 'isolation_forest')     | 0.064 [0.026, 0.11]   | 0.204 [0.166, 0.256] | 0.104 [0.066, 0.144]   | 0.325 [0.278, 0.386] | 0.103 [0.034, 0.184]    |
| ('primary', 'rolling_mad')          | 0.168 [0.08, 0.271]   | 0.208 [0.166, 0.246] | 0.036 [-0.015, 0.093]  | 0.244 [0.204, 0.285] | -0.151 [-0.205, -0.106] |
| ('primary', 'seasonal')             | 0.028 [0.0, 0.071]    | 0.088 [0.054, 0.118] | 0.006 [-0.028, 0.047]  | 0.118 [0.101, 0.138] | -0.049 [-0.104, 0.007]  |
| ('primary', 'static_threshold')     | 0.175 [0.059, 0.297]  | 0.151 [0.108, 0.201] | -0.024 [-0.116, 0.052] | 0.179 [0.147, 0.223] | -0.161 [-0.235, -0.072] |

**Findings**
1. CAHD had the highest hour-level F1 and PR-AUC on both generators. Its PR-AUC was higher than every
   baseline in 10/10 paired seeds.
2. CAHD flagged 0.9 % / 2.3 % of declared business-event hours. The baselines flagged 22–63 %. The
   ablation below shows that this comes from the context term.
3. **Incident precision did not improve.** Against the static and seasonal baselines, the CIs of the
   difference include zero. Incident precision for every detector was 0.08–0.25: most incidents (runs of
   flagged hours) do not overlap an injected episode. That would be the main obstacle to operational use.
4. Mean detection delay was 14–20 h for all methods, dominated by slow-onset causes (growth, oversizing).
5. Isolation Forest (untuned) was the weakest method by PR-AUC and flagged 52–63 % of event hours.

## 2. Per-cause episode recall (mean over seeds)

|                                         |   static_threshold |   rolling_mad |   seasonal |   isolation_forest |   cahd |
|:----------------------------------------|-------------------:|--------------:|-----------:|-------------------:|-------:|
| ('alternative', 'AI_INFERENCE_SURGE')   |               1    |          0.75 |       1    |               0.62 |   1    |
| ('alternative', 'CONCURRENCY_SPIKE')    |               0.5  |          0.5  |       1    |               0.9  |   0.9  |
| ('alternative', 'IDLE_CONSUMPTION')     |               0.68 |          0.75 |       0.96 |               1    |   0.98 |
| ('alternative', 'QUERY_INEFFICIENCY')   |               0.48 |          0.62 |       0.95 |               1    |   1    |
| ('alternative', 'RETRY_STORM')          |               0.79 |          0.42 |       0.58 |               1    |   1    |
| ('alternative', 'RUNAWAY_QUERY')        |               0.63 |          0.55 |       0.62 |               0.9  |   1    |
| ('alternative', 'WAREHOUSE_OVERSIZING') |               1    |          0.98 |       1    |               1    |   1    |
| ('alternative', 'WORKLOAD_GROWTH')      |               0.81 |          0.8  |       0.83 |               1    |   0.94 |
| ('primary', 'AI_INFERENCE_SURGE')       |               0.6  |          0.65 |       1    |               0.5  |   1    |
| ('primary', 'CONCURRENCY_SPIKE')        |               0.33 |          0.33 |       0.83 |               0.83 |   0.83 |
| ('primary', 'IDLE_CONSUMPTION')         |               0.91 |          0.92 |       1    |               0.96 |   1    |
| ('primary', 'QUERY_INEFFICIENCY')       |               0.88 |          0.71 |       0.88 |               1    |   1    |
| ('primary', 'RETRY_STORM')              |               0.69 |          0.75 |       1    |               1    |   1    |
| ('primary', 'RUNAWAY_QUERY')            |               0.9  |          0.7  |       0.8  |               0.8  |   0.8  |
| ('primary', 'WAREHOUSE_OVERSIZING')     |               0.9  |          1    |       1    |               1    |   1    |
| ('primary', 'WORKLOAD_GROWTH')          |               0.83 |          0.82 |       0.98 |               1    |   1    |

CAHD missed some concurrency spikes (0.83 / 0.90) and runaway queries (0.80 on primary). Static and
rolling-MAD baselines missed most concurrency spikes (0.33–0.50). See also `figures/fig05_*`.

## 3. Root-cause ranking, explanation stability and remediation

| Generator | Detector | RCA top-1 | RCA top-3 | RCA top-1 (cause-balanced) | SHAP RCA top-1 | Stability top-1 / top-3 Jaccard | Action accuracy | Actionable precision | Simulated saved credits | % of injected TEST excess | Naive sum (defect D3, diagnostic) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| primary | static_threshold | 0.760 [0.654, 0.850] | 0.990 | 0.869 | - | - | 0.859 | 0.478 | 436.2 | 51.4 [41.7, 59.9] | 880.4 |
| primary | rolling_mad | 0.751 [0.664, 0.845] | 0.994 | 0.871 | - | - | 0.816 | 0.298 | 433.1 | 50.6 [39.4, 60.4] | 779.9 |
| primary | seasonal | 0.649 [0.564, 0.745] | 0.918 | 0.822 | - | - | 0.888 | 0.549 | 453.9 | 55.1 [47.7, 61.6] | 736.6 |
| primary | isolation_forest | 0.496 [0.391, 0.593] | 0.716 | 0.729 | 0.470 | - | 0.790 | 0.130 | 384.8 | 45.6 [37.1, 53.1] | 492.6 |
| primary | cahd | 0.599 [0.536, 0.679] | 0.892 | 0.799 | - | 0.961 / 0.972 | 0.828 | 0.364 | 399.3 | 48.8 [36.3, 57.6] | 458.8 |
| alternative | static_threshold | 0.818 [0.725, 0.900] | 0.975 | 0.715 | - | - | 0.855 | 0.517 | 442.1 | 46.2 [40.3, 52.3] | 1115.4 |
| alternative | rolling_mad | 0.823 [0.731, 0.905] | 0.976 | 0.726 | - | - | 0.827 | 0.375 | 453.7 | 48.1 [40.7, 55.3] | 1133.0 |
| alternative | seasonal | 0.744 [0.663, 0.828] | 0.921 | 0.700 | - | - | 0.865 | 0.428 | 449.3 | 46.7 [40.1, 53.0] | 1020.5 |
| alternative | isolation_forest | 0.543 [0.432, 0.670] | 0.788 | 0.574 | 0.547 | - | 0.788 | 0.199 | 403.2 | 40.7 [33.6, 48.5] | 568.0 |
| alternative | cahd | 0.677 [0.582, 0.779] | 0.919 | 0.657 | - | 0.972 / 0.971 | 0.807 | 0.371 | 468.9 | 49.1 [42.8, 55.9] | 843.6 |

RCA top-1 per cause on CAHD incidents:

| cause                |   alternative |   primary |
|:---------------------|--------------:|----------:|
| AI_INFERENCE_SURGE   |          1    |      0.92 |
| CONCURRENCY_SPIKE    |          0    |      0    |
| IDLE_CONSUMPTION     |          0.94 |      0.97 |
| QUERY_INEFFICIENCY   |          0.98 |      0.9  |
| RETRY_STORM          |          1    |      1    |
| RUNAWAY_QUERY        |          0.1  |      0.62 |
| WAREHOUSE_OVERSIZING |          1    |      1    |
| WORKLOAD_GROWTH      |          0.29 |      0.4  |

**Findings**
1. RCA accuracy was **lower on CAHD's incidents** than on those of the static, rolling-MAD and seasonal
   baselines. All detectors share the same ranker, so this difference reflects *which* incidents each
   method finds: CAHD also catches subtler ones that are harder to attribute.
2. The fixed signatures fail for `CONCURRENCY_SPIKE` (0 % top-1; in the seed-42 run it was ranked as
   workload growth) and are weak for `WORKLOAD_GROWTH` (0.29–0.40; on AI warehouses growth raises tokens
   and is ranked as an inference surge) and, on the alternative generator, `RUNAWAY_QUERY` (0.10).
3. SHAP-based ranking for Isolation Forest (0.47 / 0.55 top-1) was about equal to the signature ranker on
   the same incidents (0.50 / 0.54).
4. Explanations were stable: top-1 cause unchanged in 96–97 % of incidents under 3 % multiplicative noise.
5. Recommendation correctness was highest for the seasonal baseline (0.89 / 0.87). CAHD scored
   0.83 / 0.81. Actionable precision (share of approved or pending actions that were correct) was only
   0.36–0.37 for CAHD.
6. **Simulated savings** were 41–55 % of the injected TEST excess for all detectors, with overlapping CIs.
   The naive per-incident sum (defect D3) would have reported 1.1–2.5× more.

## 4. CAHD ablation (10 seeds per generator)

| Generator | Variant | F1 | PR-AUC | Episode recall | Incident precision | Legit-event flag rate | RCA top-1 |
|---|---|---|---|---|---|---|---|
| primary | cahd_full | 0.483 [0.430, 0.532] | 0.539 | 0.979 | 0.180 | 0.009 | 0.599 |
| primary | no_context | 0.425 [0.372, 0.476] | 0.480 | 0.973 | 0.173 | 0.266 | 0.628 |
| primary | no_materiality_gate | 0.488 [0.437, 0.534] | 0.536 | 0.979 | 0.173 | 0.004 | 0.566 |
| primary | no_cost_gate | 0.484 [0.435, 0.531] | 0.530 | 0.979 | 0.170 | 0.004 | 0.571 |
| primary | no_structural_evidence | 0.470 [0.399, 0.532] | 0.548 | 0.951 | 0.199 | 0.002 | 0.662 |
| primary | no_ewma_persistence | 0.478 [0.430, 0.522] | 0.499 | 0.979 | 0.189 | 0.003 | 0.584 |
| primary | seasonal_plus_gates_only | 0.393 [0.325, 0.456] | 0.415 | 0.951 | 0.174 | 0.288 | 0.658 |
| alternative | cahd_full | 0.521 [0.479, 0.565] | 0.576 | 0.978 | 0.205 | 0.023 | 0.677 |
| alternative | no_context | 0.489 [0.447, 0.532] | 0.523 | 0.978 | 0.192 | 0.214 | 0.691 |
| alternative | no_materiality_gate | 0.516 [0.473, 0.560] | 0.572 | 0.978 | 0.191 | 0.024 | 0.678 |
| alternative | no_cost_gate | 0.521 [0.478, 0.565] | 0.564 | 0.978 | 0.202 | 0.022 | 0.691 |
| alternative | no_structural_evidence | 0.507 [0.460, 0.555] | 0.577 | 0.902 | 0.163 | 0.015 | 0.707 |
| alternative | no_ewma_persistence | 0.519 [0.476, 0.563] | 0.526 | 0.978 | 0.208 | 0.021 | 0.708 |
| alternative | seasonal_plus_gates_only | 0.407 [0.365, 0.450] | 0.425 | 0.878 | 0.191 | 0.272 | 0.746 |

**Findings**
- The declared-event **context** term is the only component with a large effect. Removing it costs
  0.03–0.06 F1 and raises the legitimate-event flag rate from about 1–2 % to 21–27 %.
- The **materiality gate**, which was added after inspecting seed 42, gave **no measurable benefit**
  (primary F1 0.488 without vs 0.483 with). The cost gate also had no measurable effect. Both are kept
  in v0.1 for interpretability, but the benchmark does not support them.
- Structural evidence mainly raises episode recall (+0.03 / +0.08). EWMA persistence mainly raises
  PR-AUC (+0.04 / +0.05).
- "Seasonal + gates only" performs the same as the plain seasonal baseline (F1 0.393 vs 0.395). The gates
  add nothing on their own.

## 5. Sensitivity (primary generator, seeds 42–46)

*anomaly_magnitude* (hour-level F1, primary, mean of seeds 42–46)

|   value |   static_threshold |   rolling_mad |   seasonal |   isolation_forest |   cahd |
|--------:|-------------------:|--------------:|-----------:|-------------------:|-------:|
|    0.5  |              0.239 |         0.183 |      0.239 |              0.212 |  0.287 |
|    0.75 |              0.315 |         0.24  |      0.314 |              0.233 |  0.424 |
|    1    |              0.33  |         0.251 |      0.351 |              0.259 |  0.456 |
|    1.5  |              0.373 |         0.28  |      0.381 |              0.283 |  0.478 |

*telemetry_gap_rate* (hour-level F1, primary, mean of seeds 42–46)

|   value |   static_threshold |   rolling_mad |   seasonal |   isolation_forest |   cahd |
|--------:|-------------------:|--------------:|-----------:|-------------------:|-------:|
|    0    |              0.325 |         0.251 |      0.348 |              0.264 |  0.457 |
|    0.02 |              0.33  |         0.253 |      0.357 |              0.25  |  0.467 |
|    0.05 |              0.331 |         0.252 |      0.346 |              0.26  |  0.466 |
|    0.1  |              0.338 |         0.253 |      0.348 |              0.254 |  0.46  |

*threshold_multiplier* (hour-level F1, primary, mean of seeds 42–46)

|   value |   static_threshold |   rolling_mad |   seasonal |   isolation_forest |   cahd |
|--------:|-------------------:|--------------:|-----------:|-------------------:|-------:|
|    0.8  |              0.278 |         0.235 |      0.313 |              0.17  |  0.398 |
|    0.9  |              0.306 |         0.243 |      0.336 |              0.202 |  0.429 |
|    1    |              0.33  |         0.251 |      0.351 |              0.259 |  0.456 |
|    1.1  |              0.347 |         0.262 |      0.357 |              0.246 |  0.471 |
|    1.25 |              0.321 |         0.269 |      0.37  |              0.157 |  0.472 |

*threshold_multiplier* (incident precision)

|   value |   static_threshold |   rolling_mad |   seasonal |   isolation_forest |   cahd |
|--------:|-------------------:|--------------:|-----------:|-------------------:|-------:|
|    0.8  |              0.086 |         0.079 |      0.075 |              0.241 |  0.068 |
|    0.9  |              0.116 |         0.09  |      0.092 |              0.054 |  0.089 |
|    1    |              0.167 |         0.098 |      0.112 |              0.057 |  0.118 |
|    1.1  |              0.242 |         0.112 |      0.138 |              0.102 |  0.161 |
|    1.25 |              0.366 |         0.133 |      0.198 |              0.167 |  0.255 |

- For most detectors F1 rises slightly at 1.1–1.25× the VALIDATION-calibrated threshold, so calibration
  on a 14-day window chooses thresholds that are a little too low. Raising the threshold roughly doubles
  incident precision (CAHD 0.12 → 0.26), which is the main operating-point trade-off.
- Isolation Forest's incident precision at multiplier 0.8 (0.24) is an artefact: near-total flagging
  merges into a few very long incidents.
- Telemetry gaps up to 10 % of hours barely changed F1. That is partly by construction, because hours
  without metering are excluded from scoring and counted separately.
- At half the anomaly magnitude all detectors degrade sharply. CAHD stays highest (0.29 vs ≤ 0.24).

## 6. Computational overhead and scalability (single process, shared sandbox)

Fit + score seconds per detector, and dataset generation seconds:

|   warehouses |   days |   n_queries |   n_hours |   static_threshold |   rolling_mad |   seasonal |   isolation_forest |   cahd |   generate_s |
|-------------:|-------:|------------:|----------:|-------------------:|--------------:|-----------:|-------------------:|-------:|-------------:|
|           10 |     90 |       87740 |     21600 |               0.01 |          0.03 |       0.03 |               0.55 |   0.16 |          2.6 |
|           20 |     90 |      159853 |     43200 |               0.01 |          0.06 |       0.04 |               0.8  |   0.26 |          5.3 |
|           20 |    180 |      311374 |     86400 |               0.02 |          0.11 |       0.06 |               1.38 |   0.4  |         10.3 |
|           20 |    365 |      619908 |    175200 |               0.03 |          0.2  |       0.11 |               2.27 |   0.71 |         21.1 |
|           40 |     90 |      321550 |     86400 |               0.01 |          0.13 |       0.06 |               1.37 |   0.4  |         11.4 |
|           80 |     90 |      651943 |    172800 |               0.03 |          0.25 |       0.1  |               2.22 |   0.72 |         24.4 |

Runtime is roughly linear in warehouse-hours. The heaviest detector (Isolation Forest) needed about
2.3 s for 175k warehouse-hours. Explanation time for all CAHD incidents ranged from 0.8 s (10
warehouses) to 17 s (20 warehouses × 365 days). One full benchmark seed (generate, five detectors,
explanations with SHAP, remediation) took 21–58 s.

## 7. Snowflake-connected execution (actual, not synthetic)

See the private Snowflake integration records: 43 statements, all with genuine query IDs; 7/7 data
contracts passed; SQL and Python baseline scores matched to 8.9e-16; all six ACCOUNT_USAGE views were
readable. The research warehouse used **0.0258 actual credits**.
The research account had only 1.94 credits of real consumption in 14 days, so no real-data detection
results are reported.

## 8. Discussion

On this benchmark, a simple, interpretable combination of robust seasonal statistics with declared
business context detects cost anomalies better at the hour level than the four standard baselines,
and it largely avoids alarms on planned peaks. That second property matters most to practitioners, and
it depends entirely on the business calendar being available. The weaknesses are equally clear.
Incident-level precision is poor for every method. The fixed signature ranker cannot separate causes
that move the same driver (concurrency vs growth, growth vs AI tokens). Two CAHD components we added
on intuition (materiality and cost gates) did not help. Since the simulator was written by the same
authors and its causes map one-to-one onto the explanation drivers, these results should be treated
as evidence that the software works and as a reproducible baseline for future methods, not as evidence
of real-world effectiveness.
