# Synthetic data

Datasets are not committed; they are regenerated deterministically:

```bash
scar generate-data --days 90 --warehouses 20 --seed 42                          # primary
scar generate-data --days 90 --warehouses 20 --seed 42 --generator alternative  # held-out
```

Output: `synthetic_data/<generator>_seed<seed>/` with `warehouses.csv`, `business_calendar.csv`,
`query_history.parquet`, `warehouse_metering.parquet`, `dataset_manifest.json` (config, hashes) and
`ground_truth/` (`labels.parquet`, `episodes.csv`). Seed-42 hashes are in `results/reference_hashes.json`
(valid for numpy 2.2 / pandas 2.3, see `requirements-lock.txt`). All credits are simulated.
