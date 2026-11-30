# Test plan

| ID | Type | File | What is verified |
|---|---|---|---|
| T1 | Unit | tests/unit/test_config.py | Defaults; 10 invalid configurations rejected; invalid YAML; missing file; config hash stability |
| T2 | Unit | tests/unit/test_generator.py | Determinism; seed and generator sensitivity; complete unique grid; no overlapping episodes; no anomalies on declared events; label consistency; positive excess; missing-telemetry flags; ≥100k queries at full scale; interval-union billing |
| T3 | Unit | tests/unit/test_features.py | No label columns; leakage guard; chronological splits; duplicate records removed; missing values flagged; declared events |
| T4 | Unit | tests/unit/test_detectors.py | Interface and shapes for 5 detectors; NaN on missing metering; determinism; label rejection; spike monotonicity; CAHD context only on declared events; materiality gate; plug-in detector |
| T5 | Unit | tests/unit/test_metrics.py | Point metrics; threshold calibration; incident merging; episode matching; bootstrap CI |
| T6 | Unit | tests/unit/test_explain_remediate.py | Cause signatures; required explanation fields; JSON; missing-evidence; all policy statuses; audit trail; policy coverage |
| T7 | Regression | tests/regression/test_savings_dedup.py | Defect D3: fragmented/overlapping incidents never double count; savings ≤ injected excess; wrong/blocked/FP actions save nothing |
| T8 | Regression | tests/regression/test_legit_and_overlap.py | Context reduces scores on declared events; remediation blocked during declared events |
| T9 | Regression | tests/regression/test_reproducibility.py | Seed-42 dataset hashes equal committed reference hashes (both generators) |
| T10 | Integration | tests/integration/test_pipeline_cli.py | Metric ranges; pipeline reproducibility; CLI end to end (generate, detect, explain, remediate refusal and dry-run, report, unknown run); invalid config; module entry point; quick benchmark |
| T11 | Integration | tests/integration/test_snowflake.py | Connection failures normalised; invalid timestamps and gaps in ACCOUNT_USAGE mapping; SQL literal validation; **live** probe (opt-in) |
| T12 | Security | tests/integration/test_security.py | Execution always refused; no execution path in engine; recommendations never executed; secret scan of tracked files; `.env.example` has no values |
| T13 | Installation | tests/integration/test_install.py | Fresh virtual environment install + CLI run |
| T14 | SQL contracts | sql/validation/01_data_contracts.sql | 7 contracts on the loaded Snowflake dataset |
| T15 | SQL parity | scripts/snowflake_research_run.py | SQL static-threshold score equals Python implementation |
| T16 | Dashboard | scripts/capture_dashboard.py + validate_preview | Dashboard loads and renders every tab without exceptions |

CI (`.github/workflows/ci.yml`) runs T1–T13 offline on Python 3.10 and 3.12; the live Snowflake job is
opt-in via a repository variable and secrets.
