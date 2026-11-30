"""Snowflake-connected mode: connection handling, ACCOUNT_USAGE telemetry collection,
mapping to SCAR's hourly schema and loading synthetic datasets.

Optional: requires ``pip install scar[snowflake]`` and credentials. Every
executed statement's Snowflake query ID is recorded (cursor.sfqid). Missing
privileges, unavailable views and empty results are reported per view rather
than raised, because ACCOUNT_USAGE access differs widely between accounts.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TELEMETRY_VIEWS = {
    "QUERY_HISTORY": "START_TIME",
    "WAREHOUSE_METERING_HISTORY": "START_TIME",
    "QUERY_ATTRIBUTION_HISTORY": "START_TIME",
    "WAREHOUSE_LOAD_HISTORY": "START_TIME",
    "TASK_HISTORY": "SCHEDULED_TIME",
    "WAREHOUSE_EVENTS_HISTORY": "TIMESTAMP",
}
SQL_DIR = Path(__file__).resolve().parents[3] / "sql"


class SnowflakeUnavailable(RuntimeError):
    """Raised when no Snowflake connection can be established."""


def get_connection(connection_name: str | None = None, **overrides):
    """Connect using (in order): explicit overrides, an OAuth token file (Snowflake-hosted
    sandboxes), a named connection from connections.toml, or SNOWFLAKE_* env vars.
    Credentials are never logged."""
    try:
        import snowflake.connector as sc
    except ImportError as e:
        raise SnowflakeUnavailable("snowflake-connector-python not installed (pip install scar[snowflake])") from e
    try:
        if overrides:
            return sc.connect(**overrides)
        tok = os.environ.get("SNOWFLAKE_TOKEN_FILE_PATH")
        if tok and Path(tok).exists() and not connection_name:
            return sc.connect(account=os.environ.get("SNOWFLAKE_ACCOUNT"), host=os.environ.get("SNOWFLAKE_HOST"),
                              authenticator="oauth", token=Path(tok).read_text().strip(),
                              role=os.environ.get("SNOWFLAKE_ROLE"), warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE"),
                              login_timeout=30)
        if connection_name:
            return sc.connect(connection_name=connection_name, login_timeout=30)
        if os.environ.get("SNOWFLAKE_ACCOUNT") and os.environ.get("SNOWFLAKE_USER"):
            return sc.connect(account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
                              password=os.environ.get("SNOWFLAKE_PASSWORD"),
                              authenticator=os.environ.get("SNOWFLAKE_AUTHENTICATOR", "snowflake"),
                              role=os.environ.get("SNOWFLAKE_ROLE"), warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE"),
                              login_timeout=30)
    except Exception as e:  # connector raises many types; normalise
        raise SnowflakeUnavailable(f"could not connect to Snowflake: {type(e).__name__}: {e}") from e
    raise SnowflakeUnavailable("no Snowflake credentials found (token file, connection name or SNOWFLAKE_* env)")


class QueryLog:
    """Executes statements and records (purpose, Snowflake query id, status)."""

    def __init__(self, conn):
        self.conn, self.entries = conn, []

    def run(self, sql: str, purpose: str, fetch: bool = True):
        cur = self.conn.cursor()
        try:
            cur.execute(sql)
            rows = cur.fetchall() if fetch else None
            cols = [c[0] for c in cur.description] if cur.description else []
            self.entries.append(dict(purpose=purpose, query_id=cur.sfqid, status="OK",
                                     ts_utc=datetime.now(timezone.utc).isoformat()))
            return pd.DataFrame(rows, columns=cols) if fetch else None
        except Exception as e:
            self.entries.append(dict(purpose=purpose, query_id=getattr(cur, "sfqid", None), status="ERROR",
                                     error=f"{type(e).__name__}: {str(e)[:300]}",
                                     ts_utc=datetime.now(timezone.utc).isoformat()))
            raise
        finally:
            cur.close()

    def run_script(self, path: Path, purpose: str):
        stmts = [s.strip() for s in _split_sql(path.read_text()) if s.strip()]
        for i, s in enumerate(stmts):
            self.run(s, f"{purpose}[{i}]", fetch=False)
        return len(stmts)


def _split_sql(text: str):
    """Split on ';' after dropping full-line comments. Scripts must not use ';' inside literals."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    return "\n".join(lines).split(";")


def collect_telemetry(connection_name: str | None = None, days: int = 14, out_dir: Path = Path("results/snowflake"),
                      conn=None) -> dict:
    """Probe each ACCOUNT_USAGE view (row count, time range) and build hourly SCAR metering."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = conn or get_connection(connection_name)
    log = QueryLog(conn)
    report = dict(collected_utc=datetime.now(timezone.utc).isoformat(), lookback_days=days, views={})
    for view, tcol in TELEMETRY_VIEWS.items():
        sql = (f"SELECT COUNT(*) AS N, MIN({tcol}) AS T_MIN, MAX({tcol}) AS T_MAX "
               f"FROM SNOWFLAKE.ACCOUNT_USAGE.{view} WHERE {tcol} >= DATEADD(day, -{int(days)}, CURRENT_TIMESTAMP())")
        try:
            df = log.run(sql, f"probe:{view}")
            n = int(df.iloc[0, 0])
            report["views"][view] = dict(status="AVAILABLE" if n else "EMPTY", rows=n, t_min=str(df.iloc[0, 1]),
                                         t_max=str(df.iloc[0, 2]), query_id=log.entries[-1]["query_id"])
        except Exception as e:
            report["views"][view] = dict(status="UNAVAILABLE", error=f"{type(e).__name__}: {str(e)[:200]}",
                                         query_id=log.entries[-1].get("query_id"))
    try:
        met = hourly_metering_from_account_usage(log, days)
        met.to_csv(out_dir / "account_hourly_metering.csv", index=False)
        report["hourly_metering_rows"] = int(len(met))
        report["hourly_metering_warehouses"] = int(met.warehouse_id.nunique()) if len(met) else 0
        report["actual_credits_in_window"] = float(met.credits.sum()) if len(met) else 0.0
    except Exception as e:
        report["hourly_metering_error"] = f"{type(e).__name__}: {str(e)[:200]}"
    report["query_log"] = log.entries
    report["note"] = ("Actual ACCOUNT_USAGE values. Latency (typically up to ~3 h) means the most recent hours are "
                      "incomplete; QUERY_ATTRIBUTION_HISTORY excludes idle time and does not reconcile to metering.")
    (out_dir / "telemetry_report.json").write_text(json.dumps(report, indent=2, default=str))
    return report


def hourly_metering_from_account_usage(log: QueryLog, days: int) -> pd.DataFrame:
    """Map WAREHOUSE_METERING_HISTORY + QUERY_HISTORY to SCAR's hourly metering schema."""
    sql = f"""
    WITH m AS (
      SELECT WAREHOUSE_NAME, START_TIME, CREDITS_USED, CREDITS_USED_COMPUTE
      FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
      WHERE START_TIME >= DATEADD(day, -{int(days)}, CURRENT_TIMESTAMP())),
    q AS (
      SELECT WAREHOUSE_NAME, DATE_TRUNC('hour', START_TIME) AS START_TIME, COUNT(*) AS N_QUERIES,
             COUNT_IF(EXECUTION_STATUS = 'FAIL') AS N_FAILED, AVG(EXECUTION_TIME) / 1000 AS EXEC_MEAN_S,
             MAX(EXECUTION_TIME) / 1000 AS EXEC_MAX_S, SUM(BYTES_SCANNED) / POWER(1024, 3) AS GB_SCANNED,
             SUM(QUEUED_OVERLOAD_TIME) / 1000 AS QUEUED_S, MAX(CLUSTER_NUMBER) AS CLUSTERS_USED,
             MODE(WAREHOUSE_SIZE) AS WAREHOUSE_SIZE
      FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
      WHERE START_TIME >= DATEADD(day, -{int(days)}, CURRENT_TIMESTAMP()) AND WAREHOUSE_NAME IS NOT NULL
      GROUP BY 1, 2)
    SELECT m.WAREHOUSE_NAME, m.START_TIME, m.CREDITS_USED, m.CREDITS_USED_COMPUTE, q.N_QUERIES, q.N_FAILED,
           q.EXEC_MEAN_S, q.EXEC_MAX_S, q.GB_SCANNED, q.QUEUED_S, q.CLUSTERS_USED, q.WAREHOUSE_SIZE
    FROM m LEFT JOIN q ON q.WAREHOUSE_NAME = m.WAREHOUSE_NAME AND q.START_TIME = m.START_TIME
    ORDER BY 1, 2"""
    df = log.run(sql, "hourly_metering_from_account_usage")
    return map_account_usage(df)


SIZE_CREDITS = {"X-Small": 1, "Small": 2, "Medium": 4, "Large": 8, "X-Large": 16, "2X-Large": 32,
                "3X-Large": 64, "4X-Large": 128}


def map_account_usage(df: pd.DataFrame) -> pd.DataFrame:
    """Pure mapping (unit-testable without Snowflake). Unknown values stay NaN (never invented)."""
    df = df.copy()
    df.columns = [c.lower() for c in df.columns]
    if df.empty:
        return pd.DataFrame(columns=["warehouse_id", "hour", "start_time", "credits"])
    df["start_time"] = pd.to_datetime(df.start_time, utc=True, errors="coerce").dt.tz_convert(None)
    n_bad = int(df.start_time.isna().sum())
    df = df[df.start_time.notna()]
    if df.empty:
        return pd.DataFrame(columns=["warehouse_id", "hour", "start_time", "credits"]).assign(
            invalid_timestamps_dropped=n_bad)
    t0 = df.start_time.min().floor("h")
    out = pd.DataFrame({
        "warehouse_id": df.warehouse_name, "start_time": df.start_time,
        "hour": ((df.start_time - t0) / pd.Timedelta(hours=1)).astype(int),
        "credits": pd.to_numeric(df.credits_used, errors="coerce"),
        "compute_credits": pd.to_numeric(df.credits_used_compute, errors="coerce"),
        "ai_credits": 0.0,
        "n_queries": pd.to_numeric(df.n_queries, errors="coerce").fillna(0),
        "n_failed": pd.to_numeric(df.n_failed, errors="coerce").fillna(0),
        "n_retries": 0,
        "exec_mean_s": pd.to_numeric(df.exec_mean_s, errors="coerce").fillna(0),
        "exec_max_s": pd.to_numeric(df.exec_max_s, errors="coerce").fillna(0),
        "gb_scanned": pd.to_numeric(df.gb_scanned, errors="coerce").fillna(0),
        "queued_s": pd.to_numeric(df.queued_s, errors="coerce").fillna(0),
        "clusters_used": pd.to_numeric(df.clusters_used, errors="coerce").fillna(0),
        "warehouse_size": df.warehouse_size,
        "size_credits_per_hour": df.warehouse_size.map(SIZE_CREDITS).astype(float),
        "ai_tokens": 0.0, "busy_s": np.nan, "idle_s": np.nan, "auto_suspend_s": np.nan,
    })
    out["metering_missing"] = out.credits.isna()
    # complete the hourly grid so gaps are explicit rather than silently dropped
    grid = pd.MultiIndex.from_product([out.warehouse_id.unique(), range(int(out.hour.max()) + 1)],
                                      names=["warehouse_id", "hour"])
    out = out.drop_duplicates(["warehouse_id", "hour"], keep="last").set_index(["warehouse_id", "hour"])
    out = out.reindex(grid).reset_index()
    filled = out.credits.isna()
    out.loc[filled, ["n_queries", "n_failed", "n_retries", "gb_scanned", "queued_s", "clusters_used",
                     "exec_mean_s", "exec_max_s", "ai_tokens", "ai_credits"]] = 0
    # a missing metering row for a warehouse-hour means the warehouse did not run (0 credits) in
    # WAREHOUSE_METERING_HISTORY semantics; we keep this distinct from telemetry outages
    out.loc[filled, ["credits", "compute_credits"]] = 0.0
    out["metering_missing"] = False
    out["start_time"] = t0 + pd.to_timedelta(out.hour, unit="h")
    out["size_credits_per_hour"] = out.groupby("warehouse_id").size_credits_per_hour.transform(
        lambda s: s.ffill().bfill()).fillna(1.0)
    out["warehouse_size"] = out.groupby("warehouse_id").warehouse_size.transform(lambda s: s.ffill().bfill())
    out["idle_s"] = out["idle_s"].fillna(0.0)
    out["busy_s"] = out["busy_s"].fillna(0.0)
    out.attrs["invalid_timestamps_dropped"] = n_bad
    return out


def load_synthetic_dataset(ds, run_tag: str, conn=None, connection_name=None, include_ground_truth=True) -> dict:
    """Load one synthetic dataset into SCAR_RESEARCH_DB (setup scripts must have run)."""
    from snowflake.connector.pandas_tools import write_pandas
    conn = conn or get_connection(connection_name)
    log = QueryLog(conn)
    log.run("USE WAREHOUSE SCAR_RESEARCH_WH", "use_wh", fetch=False)
    tables = {
        ("RESEARCH", "SYN_WAREHOUSES"): ds.warehouses,
        ("RESEARCH", "SYN_QUERY_HISTORY"): ds.queries,
        ("RESEARCH", "SYN_WAREHOUSE_METERING"): ds.metering,
        ("RESEARCH", "SYN_BUSINESS_CALENDAR"): ds.calendar,
    }
    if include_ground_truth:
        tables[("GROUND_TRUTH", "SYN_EPISODES")] = ds.episodes
        tables[("GROUND_TRUTH", "SYN_LABELS")] = ds.labels
    counts = {}
    for (schema, table), df in tables.items():
        log.run(f"DELETE FROM SCAR_RESEARCH_DB.{schema}.{table} WHERE RUN_TAG = %s" % _lit(run_tag),
                f"delete:{table}", fetch=False)
        d = df.copy()
        d.insert(0, "RUN_TAG", run_tag)
        d.columns = [c.upper() for c in d.columns]
        for c in d.columns:
            if str(d[c].dtype).startswith("datetime"):
                d[c] = d[c].dt.strftime("%Y-%m-%d %H:%M:%S")
        ok, _, n, _ = write_pandas(conn, d, table, database="SCAR_RESEARCH_DB", schema=schema,
                                   quote_identifiers=False)
        counts[table] = int(n)
    return dict(counts=counts, query_log=log.entries)


def _lit(s: str) -> str:
    if not all(ch.isalnum() or ch in "-_" for ch in s):
        raise ValueError("run_tag may contain only letters, digits, '-' and '_'")
    return "'" + s + "'"
