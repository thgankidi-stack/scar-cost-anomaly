"""Observable hourly feature frame.

Detectors only ever see the frame produced by :func:`build_features`. It is
built from metering, query aggregates, warehouse dimensions and the declared
business calendar. Ground-truth label columns are rejected explicitly
(:func:`assert_no_leakage`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LABEL_COLUMNS = {"is_anomaly", "label", "episode_id", "excess_credits", "cause"}
ID_COLS = ["warehouse_id", "hour", "start_time", "split"]
CONTEXT_COLS = ["industry", "workload_category", "hour_of_day", "day_of_week", "is_weekend", "declared_event",
                "metering_missing", "warehouse_size", "auto_suspend_s"]
METRIC_COLS = ["credits", "compute_credits", "ai_credits", "size_credits_per_hour", "busy_s", "idle_s",
               "queued_s", "clusters_used", "n_queries", "n_failed", "n_retries", "exec_mean_s", "exec_max_s",
               "gb_scanned", "ai_tokens"]
# derived driver signals used by CAHD, Isolation Forest and the root-cause ranker
DRIVERS = ["credits", "rate", "idle", "queue", "clusters", "fail", "exec_mean", "exec_max", "gb_per_query",
           "tok", "nq"]


class LeakageError(RuntimeError):
    pass


def assert_no_leakage(df: pd.DataFrame) -> None:
    bad = LABEL_COLUMNS.intersection(df.columns)
    if bad:
        raise LeakageError(f"label columns present in detector input: {sorted(bad)}")


def build_features(metering: pd.DataFrame, warehouses: pd.DataFrame, calendar: pd.DataFrame,
                   split_bounds: dict) -> pd.DataFrame:
    assert_no_leakage(metering)
    m = metering.copy()
    if m.duplicated(["warehouse_id", "hour"]).any():
        m = m.drop_duplicates(["warehouse_id", "hour"], keep="last")
    m = m.sort_values(["warehouse_id", "hour"], kind="mergesort").reset_index(drop=True)
    if "metering_missing" not in m:
        m["metering_missing"] = m["credits"].isna()
    m["metering_missing"] = m["metering_missing"].astype(bool) | m["credits"].isna()
    dims = warehouses[["warehouse_id", "industry", "workload_category"]]
    m = m.drop(columns=[c for c in ["industry", "workload_category"] if c in m]).merge(dims, on="warehouse_id",
                                                                                        how="left")
    m["hour_of_day"] = m.hour % 24
    m["day_of_week"] = (m.hour // 24) % 7
    m["is_weekend"] = m.day_of_week >= 5
    m["declared_event"] = False
    if calendar is not None and len(calendar):
        for r in calendar.itertuples():
            sel = (m.warehouse_id == r.warehouse_id) & (m.hour >= r.start_hour) & (m.hour < r.end_hour)
            m.loc[sel, "declared_event"] = True
    va0, va1 = split_bounds["VALIDATION"]
    m["split"] = np.where(m.hour < va0, "TRAIN", np.where(m.hour < va1, "VALIDATION", "TEST"))
    for c in METRIC_COLS:
        if c not in m:
            m[c] = 0.0
    m = m.sort_values(["warehouse_id", "hour"], kind="mergesort").reset_index(drop=True)
    cols = [c for c in ID_COLS + CONTEXT_COLS + METRIC_COLS if c in m.columns]
    out = m[cols].copy()
    assert_no_leakage(out)
    return out


def driver_signals(f: pd.DataFrame) -> pd.DataFrame:
    """Raw (non-negative) driver signals; NaN where metering is missing."""
    nq = f.n_queries.astype(float)
    d = pd.DataFrame({
        "credits": f.credits,
        "rate": f.size_credits_per_hour,
        "idle": f.idle_s / 3600.0,
        "queue": f.queued_s,
        "clusters": f.clusters_used,
        "fail": f.n_failed.astype(float),
        "exec_mean": f.exec_mean_s,
        "exec_max": f.exec_max_s,
        "gb_per_query": f.gb_scanned / nq.clip(lower=1.0),
        "tok": f.ai_tokens,
        "nq": nq,
    }, index=f.index)
    return d
