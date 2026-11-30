# Contributing

1. Create a branch from `main`; keep pull requests focused.
2. `pip install -e ".[dev,explain]"` and run `pytest -q` before pushing. CI runs the offline suite.
3. New detectors implement `scar.detectors.core.Detector` (`fit` on TRAIN only, `score` returning
   `score` and `expected_credits`, NaN for missing metering) and are registered with `@register` and in
   `scar.config.DETECTORS`. Never read ground-truth columns outside `scar.evaluation`.
4. Remediation must stay DRY_RUN. Do not add code paths that execute rendered SQL.
5. Report results only from executed runs; include the run ID and manifest. Negative results are
   welcome and should be documented in `docs/RESULTS_AND_DISCUSSION.md`.
6. Never commit credentials, account identifiers or real customer telemetry.

Style: PEP 8, 120-character lines, type hints on public functions, docstrings that state assumptions.
