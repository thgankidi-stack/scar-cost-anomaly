"""Execute the Snowflake-connected part of the SCAR study and record evidence.

    python scripts/snowflake_research_run.py [--connection NAME] [--seed 42]

Steps: setup (idempotent) -> load one synthetic dataset -> data contracts ->
SQL vs Python parity check of the static-threshold baseline -> ACCOUNT_USAGE
telemetry probe -> warehouse suspend. Every statement's Snowflake query ID is
written to results/snowflake/snowflake_run_log.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from scar.config import DataConfig, ScarConfig  # noqa: E402
from scar.detectors.core import make_detector  # noqa: E402
from scar.evaluation.pipeline import prepare  # noqa: E402
from scar.ingestion.snowflake_telemetry import (QueryLog, collect_telemetry, get_connection,  # noqa: E402
                                                load_synthetic_dataset)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--connection", default=None)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    out = ROOT / "results" / "snowflake"
    out.mkdir(parents=True, exist_ok=True)
    conn = get_connection(a.connection)
    log = QueryLog(conn)
    rep = dict(started_utc=datetime.now(timezone.utc).isoformat())
    rep["context"] = log.run("SELECT CURRENT_ROLE() AS ROLE, CURRENT_VERSION() AS VERSION, "
                             "CURRENT_REGION() AS REGION", "context").iloc[0].to_dict()
    n = 0
    for f in ["setup/01_setup.sql", "setup/02_tables.sql", "telemetry/01_account_usage_views.sql"]:
        n += log.run_script(ROOT / "sql" / f, f)
    rep["setup_statements"] = n
    log.run("USE WAREHOUSE SCAR_RESEARCH_WH", "use_wh", fetch=False)
    wh = log.run("SHOW WAREHOUSES LIKE 'SCAR_RESEARCH_WH'", "show_wh")
    wh.columns = [c.lower() for c in wh.columns]
    rep["warehouse"] = {k: str(wh.iloc[0][k]) for k in ["name", "size", "auto_suspend", "auto_resume"]}

    cfg = ScarConfig(data=DataConfig(seed=a.seed)).validate()
    ds, feats = prepare(cfg)
    tag = f"PRI-S{a.seed}"
    load = load_synthetic_dataset(ds, tag, conn=conn)
    rep["loaded_rows"] = load["counts"]
    log.entries.extend(load["query_log"])

    log.run(f"SET RUN_TAG = '{tag}'", "set_run_tag", fetch=False)
    contracts = log.run((ROOT / "sql/validation/01_data_contracts.sql").read_text().split("\n", 2)[2].rstrip().rstrip(";"),
                        "data_contracts")
    rep["data_contracts"] = contracts.to_dict(orient="records")

    # SQL implementation of the static-threshold score vs the Python implementation
    sql = f"""
    WITH p AS (
      SELECT WAREHOUSE_ID, GREATEST(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY CREDITS), 0.001) AS P95
      FROM SCAR_RESEARCH_DB.RESEARCH.V_DETECTOR_INPUT
      WHERE RUN_TAG = '{tag}' AND HOUR < {ds.meta['split_bounds']['VALIDATION'][0]} AND CREDITS IS NOT NULL
      GROUP BY 1)
    SELECT v.WAREHOUSE_ID, v.HOUR, v.CREDITS / p.P95 AS SCORE
    FROM SCAR_RESEARCH_DB.RESEARCH.V_DETECTOR_INPUT v JOIN p USING (WAREHOUSE_ID)
    WHERE v.RUN_TAG = '{tag}' AND v.CREDITS IS NOT NULL ORDER BY 1, 2"""
    sq = log.run(sql, "sql_static_threshold_scores")
    sq.columns = [c.lower() for c in sq.columns]
    det = make_detector("static_threshold").fit(feats[feats.split == "TRAIN"])
    py = feats[["warehouse_id", "hour"]].assign(py=det.score(feats).score.values).dropna()
    j = py.merge(sq, on=["warehouse_id", "hour"])
    diff = (j.py - j.score.astype(float)).abs()
    rep["sql_python_parity"] = dict(rows_compared=int(len(j)), max_abs_diff=float(diff.max()),
                                    passed=bool(len(j) == len(py) and diff.max() < 1e-6))

    tel = collect_telemetry(days=14, out_dir=out, conn=conn)
    rep["telemetry_views"] = tel["views"]
    rep["telemetry_hourly_rows"] = tel.get("hourly_metering_rows")
    rep["telemetry_actual_credits_14d"] = tel.get("actual_credits_in_window")
    log.entries.extend(tel["query_log"])

    log.run("ALTER WAREHOUSE SCAR_RESEARCH_WH SUSPEND", "suspend_wh", fetch=False) if _running(log) else None
    rep["finished_utc"] = datetime.now(timezone.utc).isoformat()
    rep["query_log"] = log.entries
    rep["note"] = "Query IDs are genuine Snowflake query IDs returned by the connector (cursor.sfqid)."
    (out / "snowflake_run_log.json").write_text(json.dumps(rep, indent=2, default=str))
    print(json.dumps({k: v for k, v in rep.items() if k != "query_log"}, indent=2, default=str))
    conn.close()


def _running(log):
    s = log.run("SHOW WAREHOUSES LIKE 'SCAR_RESEARCH_WH'", "wh_state")
    s.columns = [c.lower() for c in s.columns]
    return str(s.iloc[0]["state"]).upper() in ("STARTED", "RESUMING")


if __name__ == "__main__":
    main()
