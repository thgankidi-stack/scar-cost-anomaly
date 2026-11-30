"""Deterministic synthetic Snowflake-like workload and cost telemetry generator.

Everything produced here is SIMULATED. Credits come from a simplified model of
virtual-warehouse billing (busy time at the warehouse size, idle time until
auto-suspend, extra clusters under concurrency) plus a synthetic per-token rate
for AI inference. They are *not* Snowflake billing records and must never be
reported as such.

Generation proceeds in three steps:

1. build warehouse dimensions and a clean query workload with diurnal, weekly
   and industry-specific seasonality (including declared, legitimate business
   events such as month-end close or a retail promotion);
2. inject labelled anomaly episodes by modifying or adding queries and changing
   warehouse configuration for the episode window;
3. aggregate both the clean (counterfactual) and the observed query sets to
   hourly metering, so that per-hour *excess* credits are known exactly.

Ground-truth labels are returned in a separate table and are never joined to
the feature frame consumed by detectors. The same (config, seed) always yields
byte-identical output.

Two generator profiles exist. ``primary`` is used for development and the main
benchmark; ``alternative`` changes seasonality shape, noise distribution,
warehouse mix and episode durations to test generalisation.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..config import DataConfig

SIZES = ["XSMALL", "SMALL", "MEDIUM", "LARGE", "XLARGE", "XXLARGE"]
SIZE_CREDITS = np.array([1, 2, 4, 8, 16, 32], dtype=float)
INDUSTRIES = ["HEALTHCARE_PBM", "RETAIL_ECOMMERCE", "BANKING_FINANCE", "TELECOM", "ENTERPRISE_DATA_ENG"]
CATEGORIES = ["ETL", "BI", "INGESTION", "AI_INFERENCE"]
ANOMALY_CAUSES = ["RUNAWAY_QUERY", "QUERY_INEFFICIENCY", "WAREHOUSE_OVERSIZING", "IDLE_CONSUMPTION",
                  "RETRY_STORM", "CONCURRENCY_SPIKE", "WORKLOAD_GROWTH", "AI_INFERENCE_SURGE"]
NON_ANOMALY_LABELS = ["NORMAL", "LEGITIMATE_EVENT"]
ELIGIBLE = {
    "RUNAWAY_QUERY": ["ETL", "BI"],
    "QUERY_INEFFICIENCY": ["ETL", "INGESTION", "BI"],
    "WAREHOUSE_OVERSIZING": CATEGORIES,
    "IDLE_CONSUMPTION": ["BI", "AI_INFERENCE", "INGESTION"],
    "RETRY_STORM": ["ETL", "INGESTION"],
    "CONCURRENCY_SPIKE": ["BI"],
    "WORKLOAD_GROWTH": CATEGORIES,
    "AI_INFERENCE_SURGE": ["AI_INFERENCE"],
}
AI_CREDITS_PER_MTOKEN = 2.0   # synthetic rate, NOT a Snowflake price
USD_PER_CREDIT = 3.0          # synthetic price, NOT a contract rate
SLOTS_PER_CLUSTER = 8
EXEC_SIZE_EXPONENT = 0.6      # exec time ~ size_credits^-0.6 (sub-linear speed-up)
START = pd.Timestamp("2026-01-05 00:00:00")  # synthetic calendar, a Monday

CAT_PARAMS = {  # base queries/h, exec seconds (at base size), GB scanned, base size index
    "ETL": dict(rate=2.5, exec=240.0, gb=25.0, size=2),
    "BI": dict(rate=7.0, exec=18.0, gb=1.5, size=1),
    "INGESTION": dict(rate=4.0, exec=45.0, gb=6.0, size=0),
    "AI_INFERENCE": dict(rate=3.0, exec=20.0, gb=0.2, size=1),
}

PROFILES = {
    "primary": dict(diurnal="single_peak", weekend=0.35, sigma_exec=0.45, tail="lognormal",
                    size_shift=[0.0, 0.7, 0.3], auto_suspend=[60, 120, 300, 600], duration_scale=1.0,
                    day_noise=0.08, event_boost=(1.8, 2.6)),
    "alternative": dict(diurnal="double_peak", weekend=0.6, sigma_exec=0.6, tail="pareto_mix",
                        size_shift=[0.25, 0.5, 0.25], auto_suspend=[60, 300, 600, 900], duration_scale=1.5,
                        day_noise=0.14, event_boost=(1.5, 3.2)),
}

DURATION_H = {
    "RUNAWAY_QUERY": (2, 6), "QUERY_INEFFICIENCY": (24, 72), "WAREHOUSE_OVERSIZING": (48, 120),
    "IDLE_CONSUMPTION": (24, 72), "RETRY_STORM": (2, 8), "CONCURRENCY_SPIKE": (2, 5),
    "WORKLOAD_GROWTH": (96, 192), "AI_INFERENCE_SURGE": (3, 12),
}


@dataclass
class SyntheticDataset:
    """Container returned by :func:`generate`. ``labels`` and ``episodes`` are ground truth."""

    warehouses: pd.DataFrame
    queries: pd.DataFrame          # observed synthetic query history
    metering: pd.DataFrame         # observed hourly metering (may contain gaps)
    calendar: pd.DataFrame         # declared business events (observable context)
    labels: pd.DataFrame           # GROUND TRUTH per warehouse-hour
    episodes: pd.DataFrame         # GROUND TRUTH per episode
    meta: dict

    def hashes(self) -> dict:
        return {k: frame_hash(getattr(self, k)) for k in
                ["warehouses", "queries", "metering", "calendar", "labels", "episodes"]}


def frame_hash(df: pd.DataFrame) -> str:
    h = hashlib.sha256(pd.util.hash_pandas_object(df.reset_index(drop=True), index=False).values.tobytes())
    h.update(",".join(map(str, df.columns)).encode())
    return h.hexdigest()[:16]


def split_bounds(n_hours: int, cfg: DataConfig) -> dict:
    """Chronological split boundaries in hours (aligned to whole days)."""
    days = n_hours // 24
    tr = int(round(days * cfg.train_frac)) * 24
    va = tr + int(round(days * cfg.valid_frac)) * 24
    return {"TRAIN": (0, tr), "VALIDATION": (tr, va), "TEST": (va, n_hours)}


def split_of(hours: np.ndarray, bounds: dict) -> np.ndarray:
    out = np.full(len(hours), "TEST", dtype=object)
    out[hours < bounds["VALIDATION"][0]] = "TRAIN"
    out[(hours >= bounds["VALIDATION"][0]) & (hours < bounds["VALIDATION"][1])] = "VALIDATION"
    return out


def _diurnal(h: np.ndarray, dow: np.ndarray, cat: str, prof: dict) -> np.ndarray:
    if prof["diurnal"] == "single_peak":
        business = np.exp(-0.5 * ((h - 13.0) / 3.5) ** 2)
    else:
        business = 0.8 * np.exp(-0.5 * ((h - 10.0) / 2.0) ** 2) + 0.7 * np.exp(-0.5 * ((h - 16.0) / 2.0) ** 2)
    if cat == "BI":
        f = 0.06 + 1.7 * business
    elif cat == "AI_INFERENCE":
        f = 0.45 + 1.0 * business
    elif cat == "ETL":
        f = np.where((h >= 1) & (h <= 6), 1.8, 0.75)   # nightly batch window
    else:
        f = np.ones_like(h, dtype=float)
    wk = np.where(dow >= 5, prof["weekend"] if cat in ("BI", "AI_INFERENCE") else 0.85, 1.0)
    return f * wk


def _industry_events(industry: str, n_days: int, rng) -> list[tuple[int, int, str]]:
    """Declared, legitimate business events as (start_day, n_days, name)."""
    ev = []
    if industry == "BANKING_FINANCE":
        for m in range(30, n_days + 1, 30):
            ev.append((m - 2, 2, "MONTH_END_CLOSE"))
    elif industry == "RETAIL_ECOMMERCE":
        d = int(rng.integers(n_days // 3, n_days - 5))
        ev.append((d, 3, "PROMOTIONAL_SALE"))
    elif industry == "HEALTHCARE_PBM":
        d = int(rng.integers(n_days // 4, n_days - 8))
        ev.append((d, 5, "BENEFIT_ENROLLMENT_WINDOW"))
    elif industry == "TELECOM":
        for m in range(14, n_days, 30):
            ev.append((m, 1, "BILLING_CYCLE_RUN"))
    else:
        d = n_days - 4 if n_days > 30 else n_days // 2
        ev.append((d, 2, "QUARTER_END_REPORTING"))
    return [e for e in ev if 0 <= e[0] < n_days]


def _make_warehouses(cfg: DataConfig, rng, prof) -> pd.DataFrame:
    rows = []
    for i in range(cfg.warehouses):
        ind = INDUSTRIES[i % len(INDUSTRIES)]
        cat = CATEGORIES[(i // len(INDUSTRIES)) % len(CATEGORIES)]
        base = CAT_PARAMS[cat]["size"] + int(rng.choice([-1, 0, 1], p=prof["size_shift"]))
        base = int(np.clip(base, 0, 4))
        rows.append(dict(
            warehouse_id=f"WH{i + 1:03d}", warehouse_name=f"SYN_{ind[:4]}_{cat}_WH{i + 1:03d}",
            industry=ind, workload_category=cat, base_size=SIZES[base], base_size_idx=base,
            auto_suspend_s=int(rng.choice(prof["auto_suspend"])),
            max_clusters=3 if cat == "BI" else 1,
            rate_mult=float(rng.uniform(0.7, 1.4)), growth=float(rng.uniform(0.0, 0.25)),
            environment="PROD" if rng.random() < 0.75 else "DEV",
            owner_team=f"{ind.lower()}-{cat.lower()}-team"))
    return pd.DataFrame(rows)


def _clean_queries(cfg, whs, prof, rng, n_hours):
    hrs = np.arange(n_hours)
    hod, dow, day = hrs % 24, (hrs // 24) % 7, hrs // 24
    parts, cal = [], []
    for w in whs.itertuples():
        cp = CAT_PARAMS[w.workload_category]
        noise = np.exp(rng.normal(0, prof["day_noise"], cfg.days))[day]
        lam = cp["rate"] * w.rate_mult * cfg.query_rate_scale * _diurnal(hod, dow, w.workload_category, prof)
        lam = lam * (1 + w.growth * day / cfg.days) * noise
        event = np.zeros(n_hours, dtype=bool)
        for s, n, name in _industry_events(w.industry, cfg.days, rng):
            boost = float(rng.uniform(*prof["event_boost"]))
            m = (day >= s) & (day < s + n)
            lam = np.where(m, lam * boost, lam)
            event |= m
            cal.append(dict(warehouse_id=w.warehouse_id, industry=w.industry, event_name=name,
                            start_hour=int(s * 24), end_hour=int((s + n) * 24), declared=True))
        counts = rng.poisson(lam)
        qh = np.repeat(hrs, counts)
        k = len(qh)
        if prof["tail"] == "lognormal":
            em = rng.lognormal(0, prof["sigma_exec"], k)
        else:
            em = np.where(rng.random(k) < 0.9, rng.lognormal(0, prof["sigma_exec"], k),
                          1 + rng.pareto(2.5, k) * 2)
        parts.append(pd.DataFrame(dict(
            warehouse_id=w.warehouse_id, hour=qh, start_offset_s=rng.uniform(0, 3600, k),
            base_exec_s=cp["exec"] * em, gb_scanned=cp["gb"] * rng.lognormal(0, 0.5, k),
            ai_tokens=(rng.lognormal(np.log(20000), 0.5, k) if w.workload_category == "AI_INFERENCE"
                       else np.zeros(k)),
            status="SUCCESS", is_retry=False, query_kind="WORKLOAD", in_event=event[qh])))
    q = pd.concat(parts, ignore_index=True)
    fail = rng.random(len(q)) < 0.006
    q.loc[fail, "status"] = "FAILED"
    return q, pd.DataFrame(cal)


def _place_episodes(cfg, whs, cal, rng, n_hours, prof):
    eps = []
    busy = {w: np.zeros(n_hours, dtype=bool) for w in whs.warehouse_id}
    for r in cal.itertuples():           # keep anomalies off declared events (clean labels)
        busy[r.warehouse_id][r.start_hour:r.end_hour] = True
    n_total = int(round(cfg.episodes_per_warehouse * len(whs)))
    tries, k = 0, 0
    wlist = whs.to_dict("records")
    while k < n_total and tries < n_total * 50:
        tries += 1
        w = wlist[int(rng.integers(len(wlist)))]
        causes = [c for c in ANOMALY_CAUSES if w["workload_category"] in ELIGIBLE[c]]
        cause = causes[int(rng.integers(len(causes)))]
        lo, hi = DURATION_H[cause]
        dur = int(rng.integers(lo, hi + 1) * prof["duration_scale"])
        warm = min(24 * 7, n_hours // 4)                        # warm-up period without episodes
        if n_hours - dur - 1 <= warm:                            # does not fit this horizon
            continue
        start = int(rng.integers(warm, n_hours - dur - 1))
        if busy[w["warehouse_id"]][max(0, start - 12):start + dur + 12].any():
            continue
        busy[w["warehouse_id"]][start:start + dur] = True
        k += 1
        eps.append(dict(episode_id=f"EP{cfg.seed}-{k:04d}", warehouse_id=w["warehouse_id"], cause=cause,
                        start_hour=start, end_hour=start + dur,
                        intensity=float(rng.uniform(0.8, 1.2))))
    return pd.DataFrame(eps)


def _amp(base_effect: float, mag: float) -> float:
    return 1.0 + (base_effect - 1.0) * mag


def _inject(q, whs, eps, cfg, rng):
    """Return observed queries plus per-warehouse-hour config overrides (size, auto-suspend)."""
    n_hours = cfg.days * 24
    size = {w.warehouse_id: np.full(n_hours, w.base_size_idx) for w in whs.itertuples()}
    susp = {w.warehouse_id: np.full(n_hours, w.auto_suspend_s, dtype=float) for w in whs.itertuples()}
    q = q.copy()
    q["episode_id"] = None
    add = []
    mag = cfg.anomaly_magnitude
    for e in eps.itertuples():
        n_add_before = len(add)
        w, a, b = e.warehouse_id, e.start_hour, e.end_hour
        m = (q.warehouse_id.values == w) & (q.hour.values >= a) & (q.hour.values < b)
        hrs = np.arange(a, b)
        s = e.intensity
        if e.cause == "RUNAWAY_QUERY":
            add.append(pd.DataFrame(dict(warehouse_id=w, hour=hrs, start_offset_s=1.0,
                                         base_exec_s=3600.0 * _amp(1.5, mag * s) / 1.5,
                                         gb_scanned=900.0 * mag, ai_tokens=0.0, status="SUCCESS",
                                         is_retry=False, query_kind="RUNAWAY")))
        elif e.cause == "QUERY_INEFFICIENCY":
            f = _amp(4.0 * s, mag)
            q.loc[m, "base_exec_s"] *= f
            q.loc[m, "gb_scanned"] *= _amp(6.0 * s, mag)
        elif e.cause == "WAREHOUSE_OVERSIZING":
            size[w][a:b] = np.minimum(size[w][a:b] + (2 if mag >= 0.75 else 1), 5)
        elif e.cause == "IDLE_CONSUMPTION":
            susp[w][a:b] = 3600.0
            probes = np.repeat(hrs, 4)
            add.append(pd.DataFrame(dict(warehouse_id=w, hour=probes,
                                         start_offset_s=np.tile([0.0, 900.0, 1800.0, 2700.0], len(hrs)),
                                         base_exec_s=0.5, gb_scanned=0.0, ai_tokens=0.0, status="SUCCESS",
                                         is_retry=False, query_kind="KEEPALIVE_PROBE")))
        elif e.cause == "RETRY_STORM":
            n_per_h = rng.poisson(max(1.0, 25 * mag * s), len(hrs))
            rh = np.repeat(hrs, n_per_h)
            add.append(pd.DataFrame(dict(warehouse_id=w, hour=rh, start_offset_s=rng.uniform(0, 3600, len(rh)),
                                         base_exec_s=rng.uniform(60, 240, len(rh)) * s,
                                         gb_scanned=rng.uniform(1, 10, len(rh)), ai_tokens=0.0,
                                         status="FAILED", is_retry=True, query_kind="RETRY")))
        elif e.cause in ("CONCURRENCY_SPIKE", "WORKLOAD_GROWTH"):
            sub = q[m]
            if e.cause == "CONCURRENCY_SPIKE":
                reps = int(round(_amp(5.0 * s, mag))) - 1
                extra = pd.concat([sub] * max(reps, 0), ignore_index=True) if reps > 0 else sub.iloc[0:0]
            else:
                ramp = (sub.hour.values - a) / max(b - a, 1)
                p_dup = np.clip(_amp(1.0 + 1.5 * ramp * s, mag) - 1.0, 0, None)
                extra = pd.concat([sub[rng.random(len(sub)) < np.minimum(p_dup, 1.0)],
                                   sub[rng.random(len(sub)) < np.clip(p_dup - 1.0, 0, 1)]], ignore_index=True)
            if len(extra):
                extra = extra.copy()
                extra["start_offset_s"] = rng.uniform(0, 3600, len(extra))
                extra["query_kind"] = "WORKLOAD"
                add.append(extra.drop(columns=["episode_id", "in_event"], errors="ignore"))
        elif e.cause == "AI_INFERENCE_SURGE":
            q.loc[m, "ai_tokens"] *= _amp(10.0 * s, mag)
        q.loc[m, "episode_id"] = e.episode_id
        for d in add[n_add_before:]:
            d["episode_id"] = e.episode_id
    if add:
        ext = pd.concat(add, ignore_index=True)
        ext["in_event"] = False
        q = pd.concat([q, ext], ignore_index=True)
    return q, size, susp


def _covered_per_hour(start: np.ndarray, end: np.ndarray, n_hours: int) -> np.ndarray:
    """Seconds per hour covered by the union of intervals [start, end) (seconds since t0)."""
    if len(start) == 0:
        return np.zeros(n_hours)
    o = np.argsort(start, kind="mergesort")
    s, e = start[o], np.minimum(end[o], n_hours * 3600.0)
    run_max = np.maximum.accumulate(e)
    new_seg = np.r_[True, s[1:] > run_max[:-1]]
    seg_id = np.cumsum(new_seg) - 1
    a = s[new_seg]
    b = np.maximum.reduceat(e, np.flatnonzero(new_seg))
    _ = seg_id
    lengths = np.cumsum(np.r_[0.0, b - a])
    edges = np.arange(n_hours + 1) * 3600.0
    # C(t) = covered seconds before t
    k = np.searchsorted(a, edges, side="right")          # segments starting before t
    full = lengths[np.maximum(k - 1, 0)]
    last = np.where(k > 0, np.clip(edges - a[np.maximum(k - 1, 0)], 0, (b - a)[np.maximum(k - 1, 0)]), 0.0)
    cov = np.where(k > 0, full + last, 0.0)
    return np.diff(cov)


def _hourly(q, whs, size, susp, n_hours):
    """Aggregate a query set to hourly metering under a given configuration.

    Billed wall time is the union of [start, end + auto_suspend) over all queries
    of a warehouse (busy = union of [start, end)). Extra clusters are billed for
    busy time when average concurrency exceeds the per-cluster slot count.
    """
    q = q.sort_values(["warehouse_id", "hour", "start_offset_s"], kind="mergesort").reset_index(drop=True)
    wid = q.warehouse_id.values
    sz = np.empty(len(q), dtype=int)
    sp = np.empty(len(q))
    base = whs.set_index("warehouse_id").base_size_idx
    for w in whs.warehouse_id:
        m = wid == w
        sz[m] = size[w][q.hour.values[m]]
        sp[m] = susp[w][q.hour.values[m]]
    speed = (SIZE_CREDITS[sz] / SIZE_CREDITS[base.reindex(wid).values]) ** EXEC_SIZE_EXPONENT
    q["exec_s"] = q.base_exec_s.values / speed
    q["warehouse_size"] = np.array(SIZES)[sz]
    t0 = q.hour.values * 3600.0 + q.start_offset_s.values
    t1 = t0 + q.exec_s.values
    busy_l, bill_l = [], []
    for w in whs.warehouse_id:
        m = wid == w
        busy_l.append(_covered_per_hour(t0[m], t1[m], n_hours))
        bill_l.append(_covered_per_hour(t0[m], t1[m] + np.maximum(sp[m], 60.0), n_hours))
    busy = np.concatenate(busy_l)
    billed = np.maximum(np.concatenate(bill_l), busy)
    g = q.groupby(["warehouse_id", "hour"], sort=True)
    agg = g.agg(n_queries=("exec_s", "size"), exec_sum=("exec_s", "sum"), exec_max=("exec_s", "max"),
                n_failed=("status", lambda s: int((s == "FAILED").sum())), n_retries=("is_retry", "sum"),
                gb_scanned=("gb_scanned", "sum"), ai_tokens=("ai_tokens", "sum")).reset_index()
    grid = pd.MultiIndex.from_product([whs.warehouse_id, np.arange(n_hours)], names=["warehouse_id", "hour"])
    h = agg.set_index(["warehouse_id", "hour"]).reindex(grid).fillna(0).reset_index()
    mc = whs.set_index("warehouse_id").max_clusters.reindex(h.warehouse_id).values
    conc = np.where(busy > 0, h.exec_sum.values / np.maximum(busy, 1.0), 0.0)
    clusters = np.where(busy > 0, np.minimum(np.maximum(np.ceil(conc / SLOTS_PER_CLUSTER), 1), mc), 0).astype(int)
    queued = np.maximum(h.exec_sum.values - busy * np.maximum(clusters, 1) * SLOTS_PER_CLUSTER, 0.0) / SLOTS_PER_CLUSTER
    idle = billed - busy
    szh = np.concatenate([size[w] for w in whs.warehouse_id])
    rate = SIZE_CREDITS[szh]
    compute = (billed + busy * np.maximum(clusters - 1, 0)) / 3600.0 * rate
    ai = h.ai_tokens.values / 1e6 * AI_CREDITS_PER_MTOKEN
    h["busy_s"], h["idle_s"], h["queued_s"], h["clusters_used"] = busy, idle, queued, clusters
    h["warehouse_size"] = np.array(SIZES)[szh]
    h["size_credits_per_hour"] = rate
    h["auto_suspend_s"] = np.concatenate([susp[w] for w in whs.warehouse_id])
    h["compute_credits"], h["ai_credits"] = compute, ai
    h["credits"] = compute + ai
    h["exec_mean_s"] = np.where(h.n_queries > 0, h.exec_sum / h.n_queries.clip(lower=1), 0.0)
    h = h.rename(columns={"exec_max": "exec_max_s"})
    return h, q


def generate(cfg: DataConfig) -> SyntheticDataset:
    """Generate a full synthetic dataset for one seed. Deterministic in (cfg, seed)."""
    prof = PROFILES[cfg.generator]
    salt = 0 if cfg.generator == "primary" else 1_000_003
    rng = np.random.default_rng(cfg.seed + salt)
    n_hours = cfg.days * 24
    whs = _make_warehouses(cfg, rng, prof)
    clean_q, cal = _clean_queries(cfg, whs, prof, rng, n_hours)
    eps = _place_episodes(cfg, whs, cal, rng, n_hours, prof)
    obs_q, size, susp = _inject(clean_q, whs, eps, cfg, rng)
    base_size = {w.warehouse_id: np.full(n_hours, w.base_size_idx) for w in whs.itertuples()}
    base_susp = {w.warehouse_id: np.full(n_hours, w.auto_suspend_s, dtype=float) for w in whs.itertuples()}
    cf_h, _ = _hourly(clean_q, whs, base_size, base_susp, n_hours)
    obs_h, obs_q = _hourly(obs_q, whs, size, susp, n_hours)

    # labels (ground truth, never given to detectors)
    lab = obs_h[["warehouse_id", "hour"]].copy()
    lab["is_anomaly"] = False
    lab["label"] = "NORMAL"
    lab["episode_id"] = None
    lab["excess_credits"] = obs_h.credits.values - cf_h.credits.values
    key = {w: i for i, w in enumerate(whs.warehouse_id)}
    pos = lab.warehouse_id.map(key).values * n_hours + lab.hour.values
    order = np.argsort(pos)
    for r in cal.itertuples():
        idx = order[key[r.warehouse_id] * n_hours + np.arange(r.start_hour, min(r.end_hour, n_hours))]
        lab.loc[lab.index[idx], "label"] = "LEGITIMATE_EVENT"
    for e in eps.itertuples():
        idx = order[key[e.warehouse_id] * n_hours + np.arange(e.start_hour, e.end_hour)]
        ii = lab.index[idx]
        lab.loc[ii, ["is_anomaly", "label", "episode_id"]] = [True, e.cause, e.episode_id]
    lab.loc[~lab.is_anomaly, "excess_credits"] = 0.0
    eps = eps.copy()
    ex = lab[lab.is_anomaly].groupby("episode_id").excess_credits.sum()
    eps["excess_credits"] = eps.episode_id.map(ex).fillna(0.0)

    # telemetry gaps: metering rows missing (credits unknown); queries remain
    gap = rng.random(len(obs_h)) < cfg.telemetry_gap_rate
    for _ in range(max(1, cfg.warehouses // 10)):          # a few longer outages
        w = whs.warehouse_id.iloc[int(rng.integers(len(whs)))]
        s = int(rng.integers(0, n_hours - 12))
        gap |= (obs_h.warehouse_id.values == w) & (obs_h.hour.values >= s) & (obs_h.hour.values < s + 8)
    met = obs_h.copy()
    met["metering_missing"] = gap
    for c in ["credits", "compute_credits", "ai_credits", "busy_s", "idle_s", "queued_s", "clusters_used"]:
        met[c] = met[c].astype(float)
        met.loc[gap, c] = np.nan
    met["start_time"] = START + pd.to_timedelta(met.hour, unit="h")

    obs_q = obs_q.reset_index(drop=True)
    obs_q["query_id"] = [f"SYN-{cfg.generator[0].upper()}{cfg.seed}-{i:08d}" for i in range(len(obs_q))]
    obs_q["start_time"] = START + pd.to_timedelta(obs_q.hour * 3600 + obs_q.start_offset_s, unit="s")
    obs_q = obs_q.merge(whs[["warehouse_id", "industry", "workload_category"]], on="warehouse_id", how="left")
    queries = obs_q[["query_id", "warehouse_id", "industry", "workload_category", "hour", "start_time",
                     "warehouse_size", "exec_s", "gb_scanned", "ai_tokens", "status", "is_retry", "query_kind"]]
    truth_q = obs_q[["query_id", "episode_id"]]  # kept in meta only for evidence evaluation

    bounds = split_bounds(n_hours, cfg)
    meta = dict(config=cfg.__dict__.copy(), n_hours=n_hours, split_bounds=bounds, start=str(START),
                synthetic=True, note="All credits are simulated estimates, not Snowflake billing.",
                n_queries=int(len(queries)), n_episodes=int(len(eps)))
    ds = SyntheticDataset(whs, queries, met.drop(columns=["exec_sum"]), cal, lab, eps, meta)
    ds.meta["hashes"] = ds.hashes()
    ds.meta["_truth_query_episode"] = truth_q
    return ds
