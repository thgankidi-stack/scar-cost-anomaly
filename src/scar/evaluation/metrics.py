"""Evaluation metrics. This is the only package (with the pipeline) that reads ground truth."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score


def calibrate_threshold(score: pd.Series, y: pd.Series, multiplier: float = 1.0) -> float:
    """Threshold maximising point-wise F1 on the given (VALIDATION) rows.

    Candidates are the unique score quantiles 0.50..0.999. Identical for all detectors.
    """
    ok = score.notna()
    s, t = score[ok].values, y[ok].values.astype(bool)
    if len(s) == 0 or t.sum() == 0:
        return float(np.nanquantile(score, 0.99)) if ok.any() else np.inf
    cands = np.unique(np.quantile(s, np.r_[np.linspace(0.5, 0.99, 99), [0.995, 0.999]]))
    best, best_f1 = cands[-1], -1.0
    for c in cands:
        p = s >= c
        tp = (p & t).sum()
        f1 = 2 * tp / max(p.sum() + t.sum(), 1)
        if f1 > best_f1:
            best, best_f1 = c, f1
    return float(best * multiplier) if best > 0 else float(best)


def group_incidents(frame: pd.DataFrame, flags: pd.Series, merge_gap: int = 2) -> pd.DataFrame:
    """Merge flagged hours per warehouse into incidents; gaps <= merge_gap hours are bridged."""
    f = frame.loc[flags[flags].index, ["warehouse_id", "hour"]].sort_values(["warehouse_id", "hour"])
    rows = []
    for w, g in f.groupby("warehouse_id", sort=True):
        h = g.hour.values
        brk = np.r_[True, np.diff(h) > merge_gap + 1]
        ids = np.cumsum(brk)
        for k in np.unique(ids):
            hh = h[ids == k]
            rows.append(dict(warehouse_id=w, start_hour=int(hh.min()), end_hour=int(hh.max()) + 1,
                             n_flagged_hours=int(len(hh))))
    inc = pd.DataFrame(rows, columns=["warehouse_id", "start_hour", "end_hour", "n_flagged_hours"])
    inc.insert(0, "incident_id", [f"INC-{i + 1:05d}" for i in range(len(inc))])
    return inc


def point_metrics(score: pd.Series, flags: pd.Series, y: pd.Series) -> dict:
    ok = score.notna()
    s, p, t = score[ok], flags[ok].astype(bool), y[ok].astype(bool)
    tp, fp = int((p & t).sum()), int((p & ~t).sum())
    fn, tn = int((~p & t).sum()), int((~p & ~t).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    pr_auc = float(average_precision_score(t, s)) if t.any() and (~t).any() else float("nan")
    return dict(precision=prec, recall=rec, f1=f1, pr_auc=pr_auc, fpr=fp / (fp + tn) if fp + tn else 0.0,
                tp=tp, fp=fp, fn=fn, tn=tn, n_scored=int(ok.sum()), n_unscored=int((~ok).sum()))


def match_incidents(incidents: pd.DataFrame, episodes: pd.DataFrame) -> pd.DataFrame:
    """Attach the overlapping ground-truth episode (largest overlap) to each incident."""
    inc = incidents.copy()
    inc["episode_id"], inc["true_cause"] = None, None
    for i, r in inc.iterrows():
        e = episodes[(episodes.warehouse_id == r.warehouse_id) & (episodes.start_hour < r.end_hour)
                     & (episodes.end_hour > r.start_hour)]
        if len(e):
            ov = np.minimum(e.end_hour, r.end_hour) - np.maximum(e.start_hour, r.start_hour)
            best = e.loc[ov.idxmax()]
            inc.at[i, "episode_id"], inc.at[i, "true_cause"] = best.episode_id, best.cause
    return inc


def event_metrics(incidents: pd.DataFrame, episodes: pd.DataFrame, flags_frame: pd.DataFrame) -> dict:
    """Episode-level recall, incident precision and detection delay (hours)."""
    fl = flags_frame[flags_frame.flag]
    det, delays, per_cause = [], [], {}
    for e in episodes.itertuples():
        h = fl[(fl.warehouse_id == e.warehouse_id) & (fl.hour >= e.start_hour) & (fl.hour < e.end_hour)].hour
        hit = len(h) > 0
        det.append(hit)
        if hit:
            delays.append(int(h.min() - e.start_hour))
        per_cause.setdefault(e.cause, []).append(hit)
    inc_prec = float(incidents.episode_id.notna().mean()) if len(incidents) else 0.0
    rec = float(np.mean(det)) if det else float("nan")
    return dict(episode_recall=rec, incident_precision=inc_prec,
                event_f1=(2 * inc_prec * rec / (inc_prec + rec)) if (inc_prec + rec) > 0 else 0.0,
                n_incidents=int(len(incidents)), n_episodes=int(len(episodes)),
                detection_delay_mean_h=float(np.mean(delays)) if delays else float("nan"),
                detection_delay_median_h=float(np.median(delays)) if delays else float("nan"),
                per_cause_recall={k: float(np.mean(v)) for k, v in per_cause.items()},
                per_cause_n={k: len(v) for k, v in per_cause.items()})


def mean_ci(values, conf: float = 0.95, n_boot: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Mean with a percentile bootstrap CI over seeds (NaNs dropped)."""
    v = np.asarray([x for x in values if x is not None and not np.isnan(x)], dtype=float)
    if len(v) == 0:
        return float("nan"), float("nan"), float("nan")
    if len(v) == 1:
        return float(v[0]), float(v[0]), float(v[0])
    rng = np.random.default_rng(seed)
    bs = rng.choice(v, size=(n_boot, len(v)), replace=True).mean(axis=1)
    a = (1 - conf) / 2
    return float(v.mean()), float(np.quantile(bs, a)), float(np.quantile(bs, 1 - a))
