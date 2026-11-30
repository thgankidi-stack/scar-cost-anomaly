"""End-to-end SCAR pipeline with a file-based run store.

Stages (each persisted under ``<output_dir>/<run_id>/``):
  detect    -> features, scores, thresholds, incidents, detection metrics
  explain   -> explanations per incident, RCA metrics, explanation stability
  remediate -> DRY_RUN recommendations, audit trail, correctness, simulated savings
  report    -> markdown summary

Ground truth is stored in ``ground_truth/`` and only read for evaluation.
"""
from __future__ import annotations

import json
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .. import __version__
from ..config import ScarConfig
from ..detectors.core import CAHD, SeasonalProfile, make_detector
from ..explainability import rca
from ..features.build import assert_no_leakage, build_features
from ..remediation import engine
from ..synthetic.generator import SyntheticDataset, generate
from . import metrics as M


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return str(o)
    raise TypeError(type(o))


def dump_json(obj, path: Path):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=_json_default, allow_nan=True))


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL,
                                       cwd=Path(__file__).parent).decode().strip()
    except Exception:
        return "unknown"


def make_run_id(cfg: ScarConfig) -> str:
    return f"{cfg.data.generator[:3].upper()}-S{cfg.data.seed}-{cfg.hash()[:8]}"


def run_dir(cfg_or_dir, run_id: str) -> Path:
    base = Path(cfg_or_dir.output_dir if isinstance(cfg_or_dir, ScarConfig) else cfg_or_dir)
    return base / run_id


# ---------------------------------------------------------------------------
def prepare(cfg: ScarConfig, dataset: SyntheticDataset | None = None):
    ds = dataset or generate(cfg.data)
    feats = build_features(ds.metering, ds.warehouses, ds.calendar, ds.meta["split_bounds"])
    assert_no_leakage(feats)
    return ds, feats


def detect_one(name, params, feats, labels, episodes, cfg: ScarConfig):
    det = make_detector(name, **(params or {}))
    train = feats[feats.split == "TRAIN"]
    t0 = time.perf_counter()
    det.fit(train)
    t_fit = time.perf_counter() - t0
    t0 = time.perf_counter()
    sc = det.score(feats)
    t_score = time.perf_counter() - t0
    y = labels.is_anomaly.astype(bool).values
    y = pd.Series(y, index=feats.index)
    va, te = feats.split == "VALIDATION", feats.split == "TEST"
    thr = M.calibrate_threshold(sc.score[va], y[va], cfg.detect.threshold_multiplier)
    flags = (sc.score >= thr) & sc.score.notna()
    tf = te & flags
    inc = M.group_incidents(feats, tf, cfg.detect.merge_gap_hours)
    t_lo = int(feats.loc[te, "hour"].min())
    ep_test = episodes[episodes.end_hour > t_lo]
    inc = M.match_incidents(inc, ep_test)
    pm = M.point_metrics(sc.score[te], flags[te], y[te])
    ff = feats.loc[te, ["warehouse_id", "hour"]].assign(flag=flags[te].values)
    em = M.event_metrics(inc, ep_test, ff)
    legit = (labels.label.values == "LEGITIMATE_EVENT") & te.values & sc.score.notna().values
    pm["legit_event_flag_rate"] = float(flags.values[legit].mean()) if legit.any() else float("nan")
    out = dict(detector=name, threshold=thr, fit_s=t_fit, score_s=t_score,
               rows_per_s=len(feats) / max(t_score, 1e-9), **pm, **em)
    return det, sc, flags, inc, out


def rca_metrics(explanations: list[dict], incidents: pd.DataFrame, key="root_cause_candidates") -> dict:
    inc = incidents.set_index("incident_id")
    t1, t3, per = [], [], {}
    for e in explanations:
        tc = inc.loc[e["anomaly_id"], "true_cause"]
        if not isinstance(tc, str) or not e.get(key):
            continue
        ranked = [c["cause"] for c in e[key]]
        t1.append(ranked[0] == tc)
        t3.append(tc in ranked[:3])
        per.setdefault(tc, []).append(ranked[0] == tc)
    per_c = {k: float(np.mean(v)) for k, v in per.items()}
    return dict(rca_top1=float(np.mean(t1)) if t1 else float("nan"),
                rca_top3=float(np.mean(t3)) if t3 else float("nan"),
                rca_top1_cause_balanced=float(np.mean(list(per_c.values()))) if per_c else float("nan"),
                rca_n=len(t1), rca_per_cause_top1=per_c)


def _explain(name, det, sc, inc, feats, profile, ds, with_shap=True, stability=True):
    m = {}
    shap_vals = None
    if with_shap and name == "isolation_forest" and len(inc):
        shap_vals = _shap_by_incident(det, feats, inc)
    t0 = time.perf_counter()
    expl = rca.explain_incidents(inc, feats, sc, profile, ds.queries, name, shap_vals)
    m["explain_s"] = time.perf_counter() - t0
    m["n_explained"] = len(expl)
    m.update(rca_metrics(expl, inc))
    if shap_vals is not None:
        m.update({f"shap_{k}": v for k, v in rca_metrics(expl, inc, key="shap_root_cause_candidates").items()})
    if stability:
        te = feats.split == "TEST"
        m.update({f"stability_{k}": v for k, v in rca.explanation_stability(inc, feats[te], profile).items()})
    return expl, m


def _remediate(expl, inc, ds, run_id, cfg, ep_test):
    recs, audit = engine.recommend(expl, ds.warehouses, run_id,
                                   auto_approve_low_risk=cfg.remediation.auto_approve_low_risk)
    m = {}
    if len(recs):
        m.update({f"remediation_{k}": v for k, v in engine.recommendation_correctness(recs, inc).items()})
        m.update(engine.simulated_savings(recs, inc, ds.labels, ep_test, cfg.remediation.effectiveness))
    else:
        m["remediation_n"] = 0
    return recs, audit, m


def _test_episodes(feats, episodes):
    return episodes[episodes.end_hour > int(feats.loc[feats.split == "TEST", "hour"].min())]


def run_pipeline(cfg: ScarConfig, dataset: SyntheticDataset | None = None, persist: bool = True,
                 detectors: list[str] | None = None, explain_all: bool = True, with_shap: bool = True,
                 stability: bool = True, detector_params: dict | None = None,
                 stages=("detect", "explain", "remediate")) -> dict:
    """Run detect -> explain -> remediate for all configured detectors and evaluate."""
    t_start = time.perf_counter()
    ds, feats = prepare(cfg, dataset)
    labels, episodes = ds.labels, ds.episodes
    assert (labels[["warehouse_id", "hour"]].values == feats[["warehouse_id", "hour"]].values).all()
    run_id = make_run_id(cfg)
    names = detectors or cfg.detect.detectors
    params = dict(detector_params or {})
    if "cahd" in names and cfg.detect.cahd:
        params.setdefault("cahd", cfg.detect.cahd)
    results, artifacts = {}, {}
    profile = SeasonalProfile().fit(feats[feats.split == "TRAIN"])
    ep_test = _test_episodes(feats, episodes)
    for name in names:
        det, sc, flags, inc, m = detect_one(name, params.get(name), feats, labels, episodes, cfg)
        expl, recs, audit = [], pd.DataFrame(), []
        if "explain" in stages and (explain_all or name == "cahd"):
            expl, em = _explain(name, det, sc, inc, feats, profile, ds, with_shap, stability and name == "cahd")
            m.update(em)
            if "remediate" in stages:
                recs, audit, rm = _remediate(expl, inc, ds, run_id, cfg, ep_test)
                m.update(rm)
        results[name] = m
        artifacts[name] = dict(scores=sc, flags=flags, incidents=inc, explanations=expl, recs=recs, audit=audit)
    t_total = time.perf_counter() - t_start
    manifest = dict(
        run_id=run_id, scar_version=__version__, git_commit=git_commit(), config=cfg.to_dict(),
        config_hash=cfg.hash(), dataset_hashes=ds.meta["hashes"], n_queries=ds.meta["n_queries"],
        n_episodes=ds.meta["n_episodes"], n_test_episodes=int(len(ep_test)), stages=list(stages),
        split_bounds=ds.meta["split_bounds"], created_utc=datetime.now(timezone.utc).isoformat(),
        python=platform.python_version(), platform=platform.platform(), runtime_s=t_total,
        execution_mode="offline-synthetic",
        disclaimer="All credits and savings are SIMULATED from synthetic data; not Snowflake billing.")
    if persist:
        persist_run(cfg, run_id, manifest, results, artifacts, ds, feats)
    return dict(run_id=run_id, manifest=manifest, metrics=results, artifacts=artifacts, dataset=ds, features=feats)


def _load_stage_inputs(run, name):
    d = run["dir"]
    sc_all = pd.read_parquet(d / "scores.parquet")
    sc = pd.DataFrame({"score": sc_all[f"{name}_score"], "expected_credits": sc_all[f"{name}_expected"]})
    inc = pd.read_csv(d / f"incidents_{name}.csv")
    inc = inc.astype(object).where(inc.notna(), None)
    for c in ["start_hour", "end_hour", "n_flagged_hours"]:
        inc[c] = inc[c].astype(int)
    return sc, inc


def explain_stage(run, cfg, ds, feats, with_shap=True) -> dict:
    """CLI stage: explain persisted incidents of every detector in a run."""
    profile = SeasonalProfile().fit(feats[feats.split == "TRAIN"])
    out = {}
    for name in run["metrics"]:
        sc, inc = _load_stage_inputs(run, name)
        det = make_detector(name).fit(feats[feats.split == "TRAIN"]) if name == "isolation_forest" else None
        expl, m = _explain(name, det, sc, inc, feats, profile, ds, with_shap, stability=(name == "cahd"))
        dump_json(expl, run["dir"] / f"explanations_{name}.json")
        run["metrics"][name].update(m)
        out[name] = m
    dump_json(run["metrics"], run["dir"] / "metrics.json")
    return out


def remediate_stage(run, cfg, ds, feats) -> dict:
    """CLI stage: DRY_RUN recommendations + simulated, de-duplicated savings."""
    ep_test = _test_episodes(feats, ds.episodes)
    out = {}
    for name in run["metrics"]:
        p = run["dir"] / f"explanations_{name}.json"
        if not p.exists():
            raise FileNotFoundError(f"run explain first: {p} missing")
        expl = json.loads(p.read_text())
        _, inc = _load_stage_inputs(run, name)
        recs, audit, m = _remediate(expl, inc, ds, run["manifest"]["run_id"], cfg, ep_test)
        recs.to_csv(run["dir"] / f"recommendations_{name}.csv", index=False)
        with open(run["dir"] / f"audit_{name}.jsonl", "w") as fh:
            for row in audit:
                fh.write(json.dumps(row, default=_json_default, sort_keys=True) + "\n")
        run["metrics"][name].update(m)
        out[name] = m
    dump_json(run["metrics"], run["dir"] / "metrics.json")
    return out


def _shap_by_incident(det, feats, inc, max_rows=3000):
    rows_idx, owner = [], []
    for r in inc.itertuples():
        sel = feats.index[(feats.warehouse_id.values == r.warehouse_id) & (feats.hour.values >= r.start_hour)
                          & (feats.hour.values < r.end_hour)]
        rows_idx.extend(sel[:48])
        owner.extend([r.incident_id] * len(sel[:48]))
        if len(rows_idx) >= max_rows:
            break
    sv = rca.iforest_shap(det, feats.loc[rows_idx])
    if sv is None:
        return None
    own = pd.Series(owner, index=rows_idx)
    return {k: sv.loc[sv.index.intersection(g.index)] for k, g in own.groupby(own)}


def persist_run(cfg, run_id, manifest, results, artifacts, ds, feats):
    d = run_dir(cfg, run_id)
    (d / "ground_truth").mkdir(parents=True, exist_ok=True)
    dump_json(manifest, d / "manifest.json")
    dump_json(results, d / "metrics.json")
    feats.to_parquet(d / "features.parquet", index=False)
    ds.warehouses.to_csv(d / "warehouses.csv", index=False)
    ds.labels.to_parquet(d / "ground_truth" / "labels.parquet", index=False)
    ds.episodes.to_csv(d / "ground_truth" / "episodes.csv", index=False)
    sc = feats[["warehouse_id", "hour", "split"]].copy()
    for name, a in artifacts.items():
        sc[f"{name}_score"] = a["scores"].score.values
        sc[f"{name}_expected"] = a["scores"].expected_credits.values
        sc[f"{name}_flag"] = a["flags"].values
        a["incidents"].to_csv(d / f"incidents_{name}.csv", index=False)
        dump_json(a["explanations"], d / f"explanations_{name}.json")
        a["recs"].to_csv(d / f"recommendations_{name}.csv", index=False)
        with open(d / f"audit_{name}.jsonl", "w") as fh:
            for row in a["audit"]:
                fh.write(json.dumps(row, default=_json_default, sort_keys=True) + "\n")
    sc.to_parquet(d / "scores.parquet", index=False)
    return d


def load_run(output_dir, run_id) -> dict:
    d = Path(output_dir) / run_id
    if not (d / "manifest.json").exists():
        raise FileNotFoundError(f"run {run_id!r} not found under {output_dir}")
    return dict(dir=d, manifest=json.loads((d / "manifest.json").read_text()),
                metrics=json.loads((d / "metrics.json").read_text()))


__all__ = ["run_pipeline", "prepare", "detect_one", "load_run", "make_run_id", "CAHD"]
