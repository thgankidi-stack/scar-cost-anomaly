# Installation

Requirements: Python ≥ 3.10. Tested in this project with Python 3.12.16 on Linux.

```bash
git clone https://github.com/thgankidi-stack/snowflake-cost-anomaly-research.git
cd snowflake-cost-anomaly-research
python -m venv .venv && source .venv/bin/activate
pip install -e .                      # core: offline synthetic benchmark
pip install -e ".[explain]"           # + SHAP explanations for Isolation Forest
pip install -e ".[dashboard]"         # + Streamlit dashboard
pip install -e ".[snowflake]"         # + Snowflake-connected mode
pip install -e ".[dev]"               # + pytest
scar --version                        # scar 0.1.0
```

No Snowflake account is needed for the core software or the benchmark.

## Snowflake-connected mode (optional)

1. Configure credentials **outside the repository**: a named connection in
   `~/.snowflake/connections.toml` (preferred), or `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`,
   `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE` (+ an authenticator) as environment variables. See `.env.example`.
2. The role needs `CREATE DATABASE`/`CREATE WAREHOUSE` for setup and access to `SNOWFLAKE.ACCOUNT_USAGE`
   (IMPORTED PRIVILEGES or the relevant SNOWFLAKE database roles) for telemetry.
3. Run `python scripts/snowflake_research_run.py --connection <name>`, or only the probe:
   `scar snowflake-telemetry --connection <name> --days 14`.
4. Tear down with `sql/setup/99_teardown.sql` (drops only `SCAR_RESEARCH_DB` and `SCAR_RESEARCH_WH`).

## Verifying an installation

```bash
pytest -q                               # offline suite; Snowflake tests are skipped
SCAR_SNOWFLAKE_TESTS=1 pytest -q tests/integration/test_snowflake.py   # optional, live
```
