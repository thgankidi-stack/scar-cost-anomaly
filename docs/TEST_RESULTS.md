# Test results

All results below come from executed test runs. Nothing is reported as passed without having run.

## Local run (sandbox, 2026-11-29)

Command: `SCAR_SNOWFLAKE_TESTS=1 pytest -v --cov=scar --junitxml=experiments/pytest_junit.xml`
Environment: Python 3.12.16, numpy 2.2.6, pandas 2.3.2, scikit-learn 1.9.1, live Snowflake connection.

**101 passed, 0 failed, 0 skipped** in 132 s. Line coverage of `src/scar`: **90 %**
(full log: `experiments/pytest_output.txt`; JUnit XML: `experiments/pytest_junit.xml`).

| Module | Coverage |
|---|---|
| detectors/core.py | 98 % |
| synthetic/generator.py | 98 % |
| remediation/engine.py | 99 % |
| evaluation/metrics.py | 99 % |
| explainability/rca.py | 96 % |
| features/build.py | 96 % |
| config.py | 96 % |
| evaluation/pipeline.py | 93 % |
| cli.py | 88 % |
| ingestion/snowflake_telemetry.py | 71 % (loading path exercised by `scripts/snowflake_research_run.py`, not by pytest) |
| evaluation/benchmark.py | 60 % (ablation/sensitivity/stress exercised by the full benchmark run, not by pytest) |

## GitHub Actions (run 46283906674, commit c32cdff)

| Job | numpy / pandas | Result |
|---|---|---|
| offline-tests (3.12, locked) | 2.2.6 / 2.3.2 | 100 passed, 1 skipped (live Snowflake) |
| offline-tests (3.10, latest) | 2.2.6 / 2.3.3 | 100 passed, 1 skipped (live Snowflake) |
| offline-tests (3.12, latest) | 2.5.5 / 3.1.1 | 98 passed, 3 skipped (live Snowflake + 2 exact-hash checks: versions differ from reference) |

The two earlier CI runs (commits before c32cdff) **failed**. See defects D5 and D6.

## Snowflake-side checks

| Check | Result |
|---|---|
| Idempotent setup + telemetry views (21 statements) | executed without error; 43 logged statements, all OK, each with a Snowflake query ID |
| Load seed-42 dataset | 20 warehouses, 159,853 query rows, 43,200 metering rows, 36 calendar events, 50 episodes, 43,200 label rows |
| 7 SQL data contracts | **7/7 passed** |
| SQL vs Python static-threshold parity | 43,006 rows compared, max abs diff 8.9e-16, **passed** |
| ACCOUNT_USAGE probes (6 views) | all **AVAILABLE** |
| Warehouse | SCAR_RESEARCH_WH, X-Small, AUTO_SUSPEND 60, AUTO_RESUME true |

## Dashboard

`validate_preview.js --kind streamlit` reported `OK streamlit rendered`. Screenshot capture of all 11
tabs recorded the number of Streamlit exception elements per tab.

## Defects found and fixed during development

| ID | Found by | Description | Fix |
|---|---|---|---|
| D1 (prior prototype) | design review | Anomaly episodes could overlap legitimate events | Placement excludes declared-event windows; test `test_episodes_do_not_overlap_declared_events` |
| D3 (prior prototype) | design review | Simulated savings double counted fragmented incidents | Per-(warehouse, hour) ledger; 10 regression tests in `test_savings_dedup.py` |
| D4 | `test_clean_install_in_fresh_venv` | 14-day horizon crashed episode placement (`low >= high`) | Skip causes that do not fit the horizon |
| D5 | GitHub Actions | Exact-hash test failed on pandas 3.1/numpy 2.5 | Environment-aware check plus a locked CI job |
| D6 | GitHub Actions | Install test used `--no-build-isolation`, which failed without a local backend | Use default build isolation |
| D7 | Snowflake run | SQL splitter broke on `;` inside a string literal | Literal changed; limitation documented |
| D8 | result review | First billing model gave near-zero or negative excess for query inefficiency | Interval-union wall-clock billing |
