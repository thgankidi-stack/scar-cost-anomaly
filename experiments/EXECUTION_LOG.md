# Execution log

Chronological record of development decisions and executions in the initial implementation
session (2026-11-29, UTC). Times are approximate and taken from tool output.

| # | Step | Outcome |
|---|---|---|
| 1 | Inspected repository (`main` had only README) and the earlier, Snowflake-coupled prototype in the user workspace (`snowflake-cost-anomaly-research/`). | Reused design ideas: cause taxonomy, policy catalogue structure, CAHD concept, and known defects D1 (event overlap) and D3 (savings double-counting). New package rewritten offline-first. |
| 2 | Verified Snowflake connectivity (role, version 10.42.104). Verified GitHub read/write. SoftwareX Guide for Authors could not be fetched (HTTP 403 / egress blocked). | Manuscript follows the SoftwareX structure as known to the authoring tool; must be re-checked against the live guide. |
| 3 | First generator billing model treated busy time as perfectly packed slot-seconds; query-inefficiency episodes produced near-zero or negative excess. | Replaced with interval-union wall-clock billing (`_covered_per_hour`). All causes now produce positive excess. |
| 4 | First end-to-end run on seed 42 (all splits viewed, including TEST). CAHD F1 0.34 vs best baseline 0.19; incident precision low for all detectors. | Seed 42 designated **development seed**. |
| 5 | Diagnosed CAHD false positives on seed-42 **VALIDATION** only: mostly isolated 1-hour BI spikes with tiny absolute credits. | Added materiality gate δ = 0.1 credits/h to CAHD (a-priori value, post-hoc decision). Added "gates only" ablation for transparency. |
| 6 | Governance: single-hour incidents were receiving actionable status. | Added `persistent` check (≥ 2 h) for all detectors; also post-hoc on seed 42. |
| 7 | Snowflake run: SQL comment containing `;` broke the naïve splitter. | Comment text fixed; splitter limitation documented. Rerun succeeded: 7/7 data contracts, SQL/Python parity, 6/6 ACCOUNT_USAGE views. |
| 8 | Clean-install test failed: 14-day horizon crashed episode placement (long causes did not fit). | Fixed: causes that do not fit the horizon are skipped. |
| 9 | Test suite: 98 passed, 3 skipped; then reference hashes created and live Snowflake test run: 7 passed. | |
| 10 | Full benchmark launched: seeds 42–51 × {primary, alternative}, ablation, sensitivity, stress. | See `experiments/benchmark_console.log` and `results/benchmark/`. |
| 11 | GitHub Actions first run **failed**: exact-hash test on pandas 3.1/numpy 2.5; install test with `--no-build-isolation`. | Environment-aware hash test, locked CI job, default build isolation. Run 46283906674: 3/3 jobs green. |
| 12 | Benchmark finished (`benchmark written to results/benchmark`). Ablation showed the post-hoc materiality gate has no benefit. | Reported as a negative finding; component kept and flagged in RELEASE_READINESS. |
| 13 | Measured actual Snowflake usage of SCAR_RESEARCH_WH: 0.0258 credits over 45 queries; warehouse SUSPENDED. | the private Snowflake integration records |
| 14 | Figures generated (11, PNG+SVG+JSON). Dashboard validated and 11 screenshots captured (0 exceptions). | `figures/` |
| 15 | Library example, results document, manuscript draft and release-readiness report written. | |
