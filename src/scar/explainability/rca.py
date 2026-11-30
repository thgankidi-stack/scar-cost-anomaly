"""Explainable root-cause analysis for detected incidents.

The ranker is detector-agnostic: it scores each candidate cause by a fixed,
a-priori signature over driver deviations (robust z-scores from the TRAIN
seasonal profile). Signatures were written from domain knowledge before any
evaluation and are not fitted to labels. For Isolation Forest, an alternative
ranking from SHAP values (TreeExplainer) is available when ``shap`` is installed.

Cause scores are *evidence shares* (normalised non-negative sums); they are not
calibrated probabilities and are never labelled as such.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..detectors.core import SeasonalProfile
from ..features.build import DRIVERS

CAUSE_SIGNATURES = {
    "RUNAWAY_QUERY": {"exec_max": 1.0},
    "QUERY_INEFFICIENCY": {"exec_mean": 0.5, "gb_per_query": 0.5},
    "WAREHOUSE_OVERSIZING": {"rate": 1.0},
    "IDLE_CONSUMPTION": {"idle": 1.0},
    "RETRY_STORM": {"fail": 1.0},
    "CONCURRENCY_SPIKE": {"queue": 0.5, "clusters": 0.5},
    "WORKLOAD_GROWTH": {"nq": 1.0},
    "AI_INFERENCE_SURGE": {"tok": 1.0},
}
CAUSES = list(CAUSE_SIGNATURES)
LIMITATIONS = ("Cause ranking uses fixed driver signatures over hourly aggregates; it cannot separate causes "
               "that move the same driver, does not inspect query text or plans, and evidence shares are "
               "not probabilities.")


def rank_causes(zwin: pd.DataFrame) -> list[tuple[str, float]]:
    """Rank causes by sum_d w_cd * mean_t max(z_dt, 0) over the incident window."""
    pos = zwin[DRIVERS].clip(lower=0).mean(axis=0).fillna(0.0)
    sc = {c: float(sum(w * pos.get(d, 0.0) for d, w in sig.items())) for c, sig in CAUSE_SIGNATURES.items()}
    tot = sum(sc.values())
    ranked = sorted(sc.items(), key=lambda kv: (-kv[1], kv[0]))   # deterministic tie-break
    return [(c, (v / tot) if tot > 0 else 0.0) for c, v in ranked]


def shap_rank_causes(shap_vals: pd.DataFrame) -> list[tuple[str, float]]:
    """Same signatures, applied to mean positive SHAP contribution towards 'anomalous'."""
    pos = shap_vals.clip(lower=0).mean(axis=0)
    return rank_causes(pd.DataFrame([pos.reindex(DRIVERS).fillna(0.0)]))


def iforest_shap(detector, frame_rows: pd.DataFrame) -> pd.DataFrame | None:
    """SHAP values oriented so positive = pushes towards anomalous. None if shap unavailable."""
    try:
        import shap  # noqa: F401
    except ImportError:
        return None
    import shap
    x = detector.design_matrix(frame_rows).dropna()
    if x.empty:
        return pd.DataFrame(columns=detector.feature_names)
    ex = shap.TreeExplainer(detector.model)
    sv = ex.shap_values(x.values)
    # TreeExplainer explains the path-length based output (higher = more normal); flip sign.
    return pd.DataFrame(-np.asarray(sv), index=x.index, columns=detector.feature_names)


def explain_incidents(incidents: pd.DataFrame, frame: pd.DataFrame, scores: pd.DataFrame,
                      profile: SeasonalProfile, queries: pd.DataFrame | None, detector_name: str,
                      shap_values: dict | None = None, top_k_queries: int = 5) -> list[dict]:
    z, exp = profile.z(frame)
    key = frame.set_index(["warehouse_id", "hour"]).index
    out = []
    qidx = queries.groupby("warehouse_id") if queries is not None and len(queries) else None
    for r in incidents.itertuples():
        sel = (frame.warehouse_id.values == r.warehouse_id) & (frame.hour.values >= r.start_hour) & \
              (frame.hour.values < r.end_hour)
        rows = frame[sel]
        zw = z[sel]
        sw = scores[sel]
        ranked = rank_causes(zw)
        shap_rank = None
        if shap_values is not None and r.incident_id in shap_values:
            shap_rank = shap_rank_causes(shap_values[r.incident_id])
        contrib = zw[DRIVERS].clip(lower=0).mean(axis=0).round(4).sort_values(ascending=False)
        missing = []
        n_miss = int(rows.metering_missing.sum())
        if n_miss:
            missing.append(f"{n_miss} of {len(rows)} hours have no metering (credits unknown)")
        if rows.n_queries.sum() == 0:
            missing.append("no query history in window")
        evidence_q = []
        if qidx is not None and r.warehouse_id in qidx.groups:
            qq = qidx.get_group(r.warehouse_id)
            qq = qq[(qq.hour >= r.start_hour) & (qq.hour < r.end_hour)]
            if len(qq):
                top = qq.sort_values(["exec_s", "query_id"], ascending=[False, True]).head(top_k_queries)
                evidence_q = top.query_id.tolist()
                n_fail = int((qq.status == "FAILED").sum())
            else:
                n_fail = 0
                missing.append("query history unavailable for window (latency or permissions)")
        else:
            n_fail = 0
            missing.append("query history not supplied")
        obs = float(rows.credits.sum(skipna=True))
        expc = float(sw.expected_credits.where(rows.credits.notna()).sum(skipna=True))
        out.append(dict(
            anomaly_id=r.incident_id, detector=detector_name, warehouse_id=r.warehouse_id,
            start_hour=int(r.start_hour), end_hour=int(r.end_hour),
            observed_credits=round(obs, 4), expected_credits=round(expc, 4),
            excess_credits_estimate=round(obs - expc, 4),
            anomaly_score=round(float(np.nanmax(sw.score.values)) if sw.score.notna().any() else float("nan"), 4),
            score_semantics="uncalibrated anomaly score (not a probability)",
            root_cause_candidates=[{"cause": c, "evidence_share": round(v, 4)} for c, v in ranked[:3]],
            shap_root_cause_candidates=([{"cause": c, "evidence_share": round(v, 4)} for c, v in shap_rank[:3]]
                                        if shap_rank else None),
            feature_contributions={k: float(v) for k, v in contrib.items() if v > 0},
            supporting_evidence=dict(
                warehouse_sizes=sorted(rows.warehouse_size.dropna().unique().tolist()),
                auto_suspend_s=sorted(map(float, rows.auto_suspend_s.dropna().unique().tolist())),
                n_queries=int(rows.n_queries.sum()), n_failed=n_fail,
                max_queued_s=float(np.nanmax(rows.queued_s.values)) if rows.queued_s.notna().any() else None,
                declared_event_hours=int(rows.declared_event.sum())),
            query_ids=evidence_q,
            query_id_semantics="synthetic identifiers" if evidence_q and str(evidence_q[0]).startswith("SYN-")
            else "Snowflake QUERY_ID",
            missing_evidence=missing,
            limitations=LIMITATIONS,
        ))
    _ = key
    return out


def explanation_stability(incidents, frame, profile, n_rep: int = 5, noise: float = 0.03, seed: int = 0):
    """Share of incidents whose top-1 cause is unchanged, and mean top-3 Jaccard, under
    multiplicative lognormal noise on all observed metrics (profile held fixed)."""
    if len(incidents) == 0:
        return dict(top1_agreement=float("nan"), top3_jaccard=float("nan"))
    rng = np.random.default_rng(seed)
    metrics = ["credits", "size_credits_per_hour", "idle_s", "queued_s", "clusters_used", "n_failed",
               "exec_mean_s", "exec_max_s", "gb_scanned", "ai_tokens", "n_queries"]
    base_z, _ = profile.z(frame)
    sel_rows = []
    for r in incidents.itertuples():
        sel_rows.append((frame.warehouse_id.values == r.warehouse_id) & (frame.hour.values >= r.start_hour)
                        & (frame.hour.values < r.end_hour))
    base = [rank_causes(base_z[s]) for s in sel_rows]
    agree, jac = [], []
    for _ in range(n_rep):
        f2 = frame.copy()
        for m in metrics:
            f2[m] = f2[m] * np.exp(rng.normal(0, noise, len(f2)))
        z2, _ = profile.z(f2)
        for b, s in zip(base, sel_rows):
            p = rank_causes(z2[s])
            agree.append(p[0][0] == b[0][0])
            a3, b3 = {c for c, _ in p[:3]}, {c for c, _ in b[:3]}
            jac.append(len(a3 & b3) / len(a3 | b3))
    return dict(top1_agreement=float(np.mean(agree)), top3_jaccard=float(np.mean(jac)))
