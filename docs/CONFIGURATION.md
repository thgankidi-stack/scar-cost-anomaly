# Configuration

Configuration is YAML (see `config.yml`). Unknown keys and invalid values raise `ConfigError`
(CLI exit code 2). The SHA-256 of the resolved config (first 16 hex chars) is stored in every run
manifest, and its first 8 chars form the run ID: `<GEN>-S<seed>-<hash8>`.

| Key | Default | Valid | Meaning |
|---|---|---|---|
| `data.days` | 90 | 14–730 | Simulated days |
| `data.warehouses` | 20 | 1–500 | Virtual warehouses (5 industries × 4 categories cycle) |
| `data.seed` | 42 | int | RNG seed |
| `data.generator` | primary | primary, alternative | Generator profile (alternative = held-out) |
| `data.query_rate_scale` | 1.0 | > 0 | Scales query arrival rates |
| `data.anomaly_magnitude` | 1.0 | > 0 | Scales every injected effect: 1 + (effect − 1)·m |
| `data.episodes_per_warehouse` | 2.5 | ≥ 0 | Mean anomaly episodes per warehouse over the horizon |
| `data.telemetry_gap_rate` | 0.004 | [0, 0.5) | Probability that a metering hour is missing (plus short outages) |
| `data.train_frac` / `valid_frac` | 0.6 / 0.15 | sum < 0.95 | Chronological split fractions (whole days) |
| `detect.detectors` | all five | subset | Detectors to run |
| `detect.merge_gap_hours` | 2 | ≥ 0 | Flagged hours separated by ≤ gap merge into one incident |
| `detect.threshold_multiplier` | 1.0 | > 0 | Multiplies the VALIDATION-calibrated threshold (sensitivity analysis) |
| `detect.cahd` | {} | CAHD kwargs | e.g. `{lam: 0.25, ewma_alpha: 0.15, min_excess_credits: 0.1, use_context: true}` |
| `remediation.mode` | DRY_RUN | DRY_RUN only | Any other value is rejected |
| `remediation.effectiveness` | 0.8 | [0, 1] | Fraction of remaining excess an applied correct action is assumed to remove (simulation) |
| `remediation.auto_approve_low_risk` | true | bool | Low-risk, non-PROD policies may be auto-approved in DRY_RUN |
| `output_dir` | results/runs | path | Run store |

CLI overrides: `scar detect --seed N --generator alternative --output-dir DIR`.
