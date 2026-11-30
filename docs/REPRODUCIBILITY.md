# Reproducibility

## Determinism
- The generator uses one `numpy.random.default_rng(seed + salt)` stream per dataset (salt 0 for
  `primary`, 1,000,003 for `alternative`). Identical (config, seed) → identical table hashes.
- Isolation Forest uses `random_state=0`; all other detectors are deterministic. Ties in cause ranking
  are broken alphabetically.
- `results/reference_hashes.json` stores the seed-42 hashes of all six tables for both generators;
  `tests/regression/test_reproducibility.py` regenerates and compares them.
- CLI stages re-generate the dataset from the run manifest and refuse to continue if hashes differ.

## Reproducing the reported results
```bash
pip install -e ".[explain,dashboard,dev]"
pytest -q                                              # test evidence (docs/TEST_RESULTS.md)
scar benchmark --seeds 42,43,44,45,46,47,48,49,50,51   # results/benchmark/*
python scripts/make_figures.py                         # figures/*
```
Timing columns (`fit_s`, `score_s`, `explain_s`, scalability) depend on hardware and on concurrent load;
they were measured in a shared cloud sandbox and should be read as orders of magnitude.

## Provenance files
| File | Content |
|---|---|
| `results/benchmark/benchmark_manifest.json` | seeds, generators, base config, git commit, UTC time, wall time |
| `results/benchmark/run_registry.csv` | run ID, seed, generator, runtime, query/episode counts, 6 dataset hashes per run |
| `results/benchmark/runs/<run_id>/manifest.json` | full config, config hash, dataset hashes, Python and platform |
| `experiments/EXECUTION_LOG.md` | chronological log of development decisions and executions |
| `figures/*.json` | source artifacts for each figure |

## Environment used
Python 3.12.16; numpy 2.2.6; pandas 2.3.2; scikit-learn 1.9.1; shap 0.54.1; matplotlib 3.10.3;
streamlit 1.66.1; snowflake-connector-python 4.8.1; Linux sandbox (Snowflake-hosted agent environment).
Snowflake server version 10.42.104 at the time of the run.

## Code version of the reported benchmark
Per-run manifests written early in the benchmark record git commit `1cd15e9`; `benchmark_manifest.json`
(written at the end) records `c32cdff`, because a CI/test-only commit landed while the benchmark was
running. `git diff 1cd15e9 c32cdff -- src` is empty, i.e. the package code that produced every result is
identical. `results/REPRODUCIBILITY_MANIFEST.json` lists SHA-256 hashes of all committed result, figure
and screenshot files.
