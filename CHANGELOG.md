# Changelog

All notable changes to this project are documented here. Format: Keep a Changelog; versioning: SemVer.

## [0.1.0] - unreleased (development branch `feature/scar-initial-implementation`)

### Added
- Installable `scar` package with CLI: `generate-data`, `detect`, `explain`, `remediate --dry-run`,
  `report`, `benchmark`, `snowflake-telemetry`.
- Deterministic query-level synthetic generator: 5 industries, 4 workload categories, declared business
  events, 8 anomaly causes, telemetry gaps, counterfactual excess credits, `alternative` held-out
  profile.
- Five detectors behind a pluggable interface: static threshold, rolling median/MAD, seasonal robust z,
  Isolation Forest and the Context-Aware Hybrid Detector (CAHD).
- Explanations with ranked causes (evidence shares), feature contributions, evidence query IDs,
  missing-evidence indicators and limitations; SHAP for Isolation Forest; stability analysis.
- Policy-governed DRY_RUN remediation with risk, context, dependency, evidence and persistence checks,
  plus an audit trail.
- Benchmark runner: multi-seed, held-out generator, ablation, sensitivity, scalability, bootstrap CIs,
  paired comparisons.
- Snowflake SQL: idempotent setup and teardown, ACCOUNT_USAGE telemetry views, data contracts.
  Python adapter with query-ID logging.
- Streamlit research dashboard, figure generation, screenshot capture script.
- Test suite (unit, regression, integration, security, installation, reproducibility) and GitHub
  Actions CI.

### Fixed (relative to the earlier prototype)
- **D3**: simulated savings double-counted fragmented or overlapping incidents on one episode. They
  are now accumulated in a per-(warehouse, hour) ledger, and regression tests enforce this.
- **D1**: anomaly episodes could overlap legitimate events on the same warehouse. Placement now
  excludes declared-event windows, and a test enforces this.
- Short horizons (< about 3 weeks) crashed episode placement. Causes that do not fit are now skipped.
