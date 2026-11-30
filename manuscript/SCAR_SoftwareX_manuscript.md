# SCAR: An open-source framework for cloud data warehouse cost anomaly detection and explainable remediation

**Author:** Thirupathi Gankidi
**Affiliation:** Independent Researcher, Leander, Texas, USA
**Corresponding author:** Thirupathi Gankidi (thgankidi@gmail.com)
**ORCID:** https://orcid.org/0009-0005-0883-387X

> Draft prepared for SoftwareX (Elsevier). Not submitted. The current SoftwareX Guide for Authors could
> not be retrieved from the authoring environment (HTTP 403). The structure below follows the
> SoftwareX original-software-publication template (code metadata table, sections 1–5) as known to the
> authoring tool and **must be checked against the live guide and template before submission**,
> including word and figure limits. All numbers come from executed runs in this repository.

## Abstract

Spending on cloud data warehouses is driven by warehouse size, idle time before auto-suspend, query
efficiency, retries, concurrency scaling and, increasingly, AI inference. A cost alert says that spend
moved. It does not say why, and it does not separate a real anomaly from a planned business peak. SCAR
is an open-source Python package for hourly, warehouse-level cost anomaly detection on Snowflake. It
explains each anomaly with ranked root-cause candidates and evidence, and produces policy-governed
remediation recommendations in a dry-run-only mode. SCAR includes a deterministic, query-level
synthetic benchmark with eight labelled anomaly causes, declared legitimate business events, missing
telemetry and counterfactual excess credits. It also includes five detectors behind a common
interface, an evaluation harness, a command-line interface, SQL for Snowflake telemetry, and a
dashboard. The core runs without Snowflake access.

**Keywords:** Snowflake; FinOps; cost anomaly detection; explainability; remediation; synthetic benchmark

## Code metadata

| Nr. | Code metadata description | Value |
|---|---|---|
| C1 | Current code version | v0.1.0 (planned release) |
| C2 | Permanent link to code/repository used for this code version | https://github.com/thgankidi-stack/snowflake-cost-anomaly-research (currently private; must be made public and archived, e.g. Zenodo DOI, before submission) |
| C3 | Permanent link to reproducible capsule | none yet |
| C4 | Legal code license | Apache-2.0 |
| C5 | Code versioning system used | git |
| C6 | Software code languages, tools and services used | Python 3.10+, SQL (Snowflake), Streamlit; numpy, pandas, scikit-learn, shap (optional), matplotlib, pyarrow; optional Snowflake connector |
| C7 | Compilation requirements, operating environments and dependencies | No compilation. `pip install -e .`; tested on Linux with Python 3.12.16 |
| C8 | Link to developer documentation/manual | `README.md` and `docs/` in the repository |
| C9 | Support email for questions | thgankidi@gmail.com |

## 1. Motivation and significance

Snowflake meters virtual-warehouse compute by the second, with a 60-second minimum each time
a warehouse starts. Compute usage includes idle time before auto-suspend, and credit consumption
scales with warehouse size and the number of running clusters [1,2]. Most cost
excursions practitioners see therefore have operational causes. Examples include a warehouse resized
and never reverted, an auto-suspend setting raised for a debugging session, a pipeline stuck in a retry
loop, a dashboard refresh storm, a query that lost partition pruning, or a surge in AI function usage.
Telemetry for all of these is available in `SNOWFLAKE.ACCOUNT_USAGE` (QUERY_HISTORY,
WAREHOUSE_METERING_HISTORY, QUERY_ATTRIBUTION_HISTORY, WAREHOUSE_LOAD_HISTORY, TASK_HISTORY,
WAREHOUSE_EVENTS_HISTORY) [3]. These views are available only after a delay. Per-query attribution
excludes idle time, so it does not reconcile to metering [4].

Snowflake provides budgets and automatic cost-anomaly detection. The documented algorithm works on
*daily* consumption at account, organization or tag-defined monitor scope. It needs at least 30 days
of history and does not identify anomalies when the previous seven days used fewer than 10
credits [5]. Snowflake also offers general time-series anomaly detection as an ML function [6]. These
tools answer "did spend move?". The question SCAR addresses is narrower and more operational: within
which warehouse and hour, against what expectation, most likely why, and what governed action would
follow.

On the research side, unsupervised anomaly detection on operational time series is well studied
[7–10], and model-agnostic attribution methods such as SHAP are widely used to explain detector
outputs [11,12]. Public cost-anomaly benchmarks with known causes, however, are not available to us.
Real billing data is confidential, and its anomalies are unlabelled. In our view, the lack of an open,
labelled, cause-annotated benchmark makes it hard to compare detectors, root-cause rankers and
remediation policies reproducibly. We did not carry out a systematic literature review, and we make no
claim of algorithmic novelty. SCAR's contribution is software: a reproducible benchmark plus a modular
pipeline from detection to explanation to governed (dry-run) remediation, with evaluation built in.

## 2. Software description

### 2.1 Architecture

SCAR is a Python package (`src/scar`) with seven modules (Fig. 1):

- `synthetic` simulates queries per warehouse with diurnal, weekly and industry-specific seasonality.
  It covers five stylised industries: healthcare/pharmacy benefits, retail, banking, telecom and
  enterprise data engineering. Each industry has declared events such as month-end close, a
  promotional sale, a benefit-enrolment window, a billing run or quarter-end reporting. Billed time is
  the union of [start, end + auto-suspend) intervals, and credits scale with size and clusters. The
  module injects eight anomaly causes (runaway query, query inefficiency, warehouse oversizing, idle
  consumption, retry storm, concurrency spike, abnormal workload growth, AI inference surge) by changing
  queries or configuration. It then re-simulates the clean workload to obtain exact per-hour excess
  credits. Metering gaps model missing telemetry. A second `alternative` profile changes seasonality,
  noise, tails, sizes and durations and serves as a held-out generator.
- `features` builds the observable warehouse-hour frame and rejects any ground-truth column
  (`assert_no_leakage`). It removes duplicates, flags missing metering and joins the business calendar.
- `detectors` defines a `Detector` interface (`fit` on TRAIN, `score` → anomaly score and expected
  credits) with a registry. It ships a static P95 threshold, a causal rolling median/MAD, a seasonal
  robust z-score (hour-of-day × weekend profile [13]), Isolation Forest [7,14], and a Context-Aware
  Hybrid Detector (CAHD). CAHD combines (i) the seasonal robust z-score of credits, (ii) a
  volume-elasticity discount that applies *only* during declared business events, (iii) a cost and
  materiality gate (at least 0.1 credits/h above expectation), (iv) bounded evidence from structural
  drivers (size rate, idle fraction, failures, execution time, bytes per query, tokens), and (v) a causal
  EWMA [15] so that slow drifts accumulate. All detectors return no score when metering is missing.
- `explainability` turns each incident into a record with observed and expected credits, the score
  (marked uncalibrated), top-3 causes ranked by fixed driver signatures (reported as evidence shares,
  not probabilities), feature contributions, operational evidence, evidence query IDs, missing-evidence
  indicators and stated limitations. For Isolation Forest, SHAP TreeExplainer values [12] give an
  alternative ranking.
- `remediation` maps causes to eight policies covering right-sizing, auto-suspend, query optimisation,
  statement timeouts, retry-storm control, concurrency management, scheduling/budgets and AI budgets.
  Each policy has a risk level, approval requirement, declared-event block, dependency check and minimum
  evidence share. Incidents shorter than 2 h go to review. SQL is rendered for review and never executed;
  `execute()` always raises. Every recommendation produces an audit record.
- `evaluation` calibrates each detector's threshold on VALIDATION with the same procedure (maximum
  hour-level F1), groups flagged TEST hours into incidents, and computes hour-level, event-level, RCA,
  stability, remediation and savings metrics. It also runs multi-seed benchmarks, ablations,
  sensitivity and scalability studies. Simulated savings are accumulated in a set keyed by
  (warehouse, hour), so fragmented or overlapping incidents on one episode cannot be counted twice.
  This fixes a double-counting defect in our earlier prototype (Section 4).
- `ingestion` (optional) connects to Snowflake, probes the six ACCOUNT_USAGE views, maps them to the
  hourly schema and loads synthetic datasets. It records every Snowflake query ID. `sql/` holds
  idempotent setup and teardown for an isolated database and an X-Small warehouse with
  `AUTO_SUSPEND = 60`, telemetry views, and data contracts.

### 2.2 Functionalities

The `scar` command exposes `generate-data`, `detect`, `explain`, `remediate --dry-run` (the command
refuses without the flag), `report`, `benchmark` and `snowflake-telemetry`. Runs are stored under a
deterministic run ID derived from the configuration hash. Each run's manifest records the
configuration, six dataset hashes, git commit, timestamps and platform. Later stages regenerate the
dataset and refuse to continue if any hash differs. A Streamlit dashboard shows consumption trends,
actual vs expected credits with anomaly timelines, model comparisons, root-cause rankings and evidence,
recommendations and simulated savings, confusion matrices, experiments, run history, actual Snowflake
telemetry, and the limitations. Every view is labelled synthetic or actual.

## 3. Illustrative examples

```bash
pip install -e ".[explain]"
scar generate-data --days 90 --warehouses 20 --seed 42     # 159,853 synthetic queries, 50 episodes
scar detect --config config.yml                            # run_id PRI-S42-<hash>
scar explain --run-id PRI-S42-<hash>
scar remediate --run-id PRI-S42-<hash> --dry-run
```

Fig. 3 shows one warehouse from seed 42: observed and expected credits, ground-truth episodes and CAHD
flags. One real record from that run is incident `INC-00057` on warehouse WH008 (a SMALL BI warehouse
running at LARGE during an injected oversizing episode). Over hours 1638–1644 it observed 2.45
simulated credits against 0.53 expected, with score 7.30 (uncalibrated). The top-3 causes were
WAREHOUSE_OVERSIZING (evidence share 0.67), IDLE_CONSUMPTION (0.08) and WORKLOAD_GROWTH (0.08). The
largest feature contribution was the size-rate driver (robust z 6.1). The evidence lists the observed
size (LARGE) and five synthetic query IDs, and the missing-evidence list is empty. The recommendation
rendered `ALTER WAREHOUSE SYN_BANK_BI_WH008 SET WAREHOUSE_SIZE = 'SMALL'`, together with its rollback
statement. Its status was `PENDING_APPROVAL` because right-sizing is a medium-risk policy that requires
approval. Nothing was executed. In the same run, CAHD produced 154 recommendations: 124 went to
`NEEDS_REVIEW` (mostly incidents shorter than 2 h), 22 were auto-approved in dry-run and 8 were pending
approval.

The same code ran against a Snowflake account (`scripts/snowflake_research_run.py`). It loaded the
seed-42 dataset (159,853 query rows, 43,200 metering rows), and all seven SQL data contracts passed
(complete grid, no duplicate keys, no overlapping episodes, no label columns in the detector view,
non-negative credits, missing rows flagged). A SQL implementation of the static baseline matched the
Python scores to 8.9 × 10⁻¹⁶. All six ACCOUNT_USAGE views were readable. The research account recorded
only 1.94 actual credits in the 14-day window, so no detection results are reported on real
telemetry.

## 4. Evaluation and impact

**Protocol.** We used 10 seeds (42–51) × 2 generators. Each dataset covers 90 days and 20 warehouses,
with about 161,000 queries and 50 episodes, of which 7–18 overlap TEST. Splits are chronological: TRAIN
days 0–54, VALIDATION 54–68, TEST 68–90. Detectors are fitted on TRAIN, which includes unlabelled
anomalies. Thresholds are calibrated on VALIDATION, and metrics are computed on TEST. We report means
with 95 % percentile-bootstrap CIs over seeds.

**Detection (Table 1, Fig. 2).** Hour-level F1 was 0.483 [0.430, 0.532] for CAHD on the primary
generator, against 0.276–0.395 for the baselines. On the alternative generator it was 0.521 [0.479,
0.565] against 0.275–0.406. PR-AUC was higher for CAHD in all 10 paired seeds against every baseline on
both generators. CAHD flagged 0.9 % (primary) and 2.3 % (alternative) of declared business-event hours,
compared with 22–63 % for the baselines. Episode recall was 0.98 for CAHD, 0.95/0.88 for seasonal and
0.92/0.97 for Isolation Forest.

**Negative and mixed findings.** CAHD did not improve incident precision over the static and seasonal
baselines. Paired differences: −0.02 [−0.12, 0.05] and +0.01 [−0.03, 0.05] (primary). Incident precision
was low for every detector (0.08–0.25), so most incidents do not overlap an injected episode. Root-cause
top-1 accuracy was lower on CAHD's incidents (0.60/0.68) than on those of the static, rolling-MAD and
seasonal baselines (0.65–0.82). Because the ranker is shared, this mainly reflects that the baselines
miss subtler incidents. On CAHD's incidents the signature ranker never identified concurrency spikes
(0 % top-1; in the inspected seed-42 run it ranked them as workload growth) and often failed on
workload growth (0.29–0.40; on AI warehouses growth raises tokens and is ranked as an inference surge).
Seasonal-baseline recommendations were the most often correct (0.89/0.87 vs 0.83/0.81 for CAHD). Mean
detection delay was 14–20 h for all methods, driven by slow-onset causes.

**Explanations and remediation.** On CAHD incidents, the RCA top-3 accuracy was 0.89/0.92 and the
top-1 agreement under 3 % input noise was 0.96/0.97. Simulated, de-duplicated savings were 41–55 % of
the injected TEST excess for all detectors, and the CI ranges overlap. The naive per-incident sum
would have overstated savings by 1.1–2.5×. This is the magnitude of the defect we found in our earlier
prototype; regression tests now prevent it.

**Ablation, sensitivity and scalability.** The declared-event context term was the only CAHD component
with a large effect. Without it, F1 fell by 0.03–0.06 and the legitimate-event flag rate rose to
21–27 %. Structural evidence raised episode recall (+0.03/+0.08), and the EWMA term raised PR-AUC
(+0.04/+0.05). The materiality and cost gates had no measurable benefit, and seasonal-plus-gates
matched the plain seasonal baseline (F1 0.393 vs 0.395). We report this because the materiality gate
was added after inspecting the development seed. Thresholds calibrated on the 14-day VALIDATION window
were slightly too low for all detectors: raising them by 25 % roughly doubled CAHD's incident precision
(0.12 → 0.26 on seeds 42–46). Telemetry gaps of up to 10 % of hours barely changed F1, partly because
unscored hours are excluded. At half the anomaly magnitude all detectors degraded (CAHD F1 0.29, others
≤ 0.24). Excluding the development seed did not change any conclusion (CAHD F1 0.500/0.531, best baseline
0.418/0.418). Fit-plus-score time grew roughly linearly, to at most 2.3 s (Isolation Forest) for 175,000
warehouse-hours (20 warehouses × 365 days, 619,908 queries) on a single process.

**Impact.** We see SCAR as useful for research and practice in three ways. First, it provides a
labelled, reproducible cost-anomaly benchmark with known causes and counterfactual excess, which
supports detector and RCA comparisons that are impossible on unlabelled billing data. Second, the
detector interface lets new methods be evaluated under an identical, leakage-guarded protocol. Third,
the governance and savings-ledger components make the gap between "anomaly detected" and "credits
saved" explicit and testable. We have no evidence of adoption outside the authors at the time of
writing.

## 5. Limitations and conclusions

All evaluation is on synthetic data produced by the authors' own simulator. Each cause changes a
quantity that one explanation driver observes directly, which favours signature RCA and CAHD's
structural term. The billing model omits resume minimums, cloud-services credits, warehouse
generations, serverless features and real AI pricing. Seed 42 was the development seed; the CAHD
materiality gate and the 2-hour governance rule were added after inspecting it. Baselines were not
tuned beyond threshold calibration, and stronger alternatives (STL-based methods [13], tuned or
per-warehouse Isolation Forests, Snowflake's ML functions [6]) were not evaluated. Remediation was
never executed, and no human-in-the-loop or real-telemetry study was performed.

SCAR v0.1 shows that a modular, offline-reproducible pipeline from detection to explanation to governed
dry-run remediation is practical for Snowflake cost telemetry. On its own benchmark, a simple
context-aware combination of robust statistics improves hour-level detection and suppresses alarms on
declared business events. Incident precision and root-cause ranking remain the clear weaknesses.
Future work: evaluation on real, labelled incidents; cause-specific detectors for concurrency and
growth; learned rather than fixed RCA signatures; and verified post-remediation measurement.

### Sensitivity to excluding development seed 42

Across seeds 43–51, CAHD achieved the highest mean hour-level F1 on both synthetic
profiles. Its F1 was 0.500 on the primary profile and 0.531 on the alternative
profile, compared with 0.418 on both profiles for the seasonal baseline. CAHD
outperformed each baseline on PR-AUC in all nine paired seeds on both profiles
and flagged the fewest declared business-event hours. Incident precision remained
low at 18.1% and 21.0%, respectively. Top-1 root-cause accuracy trailed the
static-threshold, rolling-MAD, and seasonal baselines on both profiles.

## Software and data availability

Code, SQL, synthetic data generator, benchmark outputs (`results/benchmark/`), figures with provenance
sidecars and the test logs are in the repository. Synthetic datasets are regenerated deterministically
from seeds, and reference hashes are committed. No real customer data is included.

## Declaration of competing interest

The author declares no competing interests.

## Funding

This work received no external funding or in-kind support.

## CRediT author statement

Thirupathi Gankidi: Conceptualization, Software, Validation, Writing – review & editing.

## Declaration of generative AI and AI-assisted technologies in the manuscript preparation process

The author used Snowflake Cortex Code to assist with software implementation,
experiment execution, and drafting the documentation and manuscript. The author
reviewed and edited the AI-assisted content and takes full responsibility for
the published article.

## References

All bibliographic details below were written from the authoring tool's knowledge, and the Snowflake
URLs were retrieved through the Snowflake documentation search on 2026-11-29. **Every reference must
be verified by the authors (DOIs, pages) before submission.**

1. Dageville B, Cruanes T, Zukowski M, et al. The Snowflake Elastic Data Warehouse. In: Proc. 2016 ACM SIGMOD International Conference on Management of Data; 2016. p. 215–226. doi:10.1145/2882903.2903741.
2. Snowflake Inc. Warehouse considerations. Snowflake Documentation. https://docs.snowflake.com/en/user-guide/warehouses-considerations (accessed 2026-11-29).
3. Snowflake Inc. Account Usage. Snowflake Documentation. https://docs.snowflake.com/en/sql-reference/account-usage (accessed 2026-11-29).
4. Snowflake Inc. QUERY_ATTRIBUTION_HISTORY view. Snowflake Documentation. https://docs.snowflake.com/en/sql-reference/account-usage/query_attribution_history (accessed 2026-11-29).
5. Snowflake Inc. Introduction to cost anomalies. Snowflake Documentation. https://docs.snowflake.com/en/user-guide/cost-anomalies (accessed 2026-11-29).
6. Snowflake Inc. ANOMALY_DETECTION (SNOWFLAKE.ML). Snowflake Documentation. https://docs.snowflake.com/en/sql-reference/classes/anomaly_detection (accessed 2026-11-29).
7. Liu FT, Ting KM, Zhou Z-H. Isolation Forest. In: Proc. 8th IEEE International Conference on Data Mining (ICDM); 2008. p. 413–422. doi:10.1109/ICDM.2008.17.
8. Chandola V, Banerjee A, Kumar V. Anomaly detection: A survey. ACM Computing Surveys. 2009;41(3):15. doi:10.1145/1541880.1541882.
9. Laptev N, Amizadeh S, Flint I. Generic and scalable framework for automated time-series anomaly detection. In: Proc. 21st ACM SIGKDD; 2015. p. 1939–1947. doi:10.1145/2783258.2788611.
10. Hochenbaum J, Vallis OS, Kejariwal A. Automatic anomaly detection in the cloud via statistical learning. arXiv:1704.07706; 2017.
11. Lundberg SM, Lee S-I. A unified approach to interpreting model predictions. In: Advances in Neural Information Processing Systems 30; 2017.
12. Lundberg SM, Erion G, Chen H, et al. From local explanations to global understanding with explainable AI for trees. Nature Machine Intelligence. 2020;2:56–67. doi:10.1038/s42256-019-0138-9.
13. Cleveland RB, Cleveland WS, McRae JE, Terpenning I. STL: A seasonal-trend decomposition procedure based on loess. Journal of Official Statistics. 1990;6(1):3–73.
14. Pedregosa F, Varoquaux G, Gramfort A, et al. Scikit-learn: Machine learning in Python. Journal of Machine Learning Research. 2011;12:2825–2830.
15. Roberts SW. Control chart tests based on geometric moving averages. Technometrics. 1959;1(3):239–250. doi:10.1080/00401706.1959.10489860.
16. Rousseeuw PJ, Croux C. Alternatives to the median absolute deviation. Journal of the American Statistical Association. 1993;88(424):1273–1283. doi:10.1080/01621459.1993.10476408.

## Figures (from `figures/`, PNG + SVG)

- Fig. 1 `fig01_architecture` — module architecture (schematic).
- Fig. 2 `fig02_method_comparison` — detector comparison with 95 % CIs, both generators.
- Fig. 3 `fig09_example_timeline` — observed vs expected credits, episodes and CAHD flags.
- Fig. 4 `fig05_per_cause_recall_primary` — per-cause episode recall.
- Fig. 5 `fig06_ablation` — CAHD ablation.
- Fig. 6 `fig10_remediation` — de-duplicated simulated savings and recommendation correctness.

## Table 1 — TEST-split detection metrics (mean over 10 seeds)

See `results/benchmark/summary.csv`; reproduced in README.md and docs/RESULTS_AND_DISCUSSION.md.
