"""Benchmark: multi-seed baseline comparison, held-out generator, ablation,
sensitivity, stress and scalability experiments.

Every row written here comes from an actual execution in this process; nothing
is interpolated. Confidence intervals are percentile bootstrap intervals over
seeds (n = number of seeds), which are wide for small n.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .. import __version__
from ..config import load_config
from ..synthetic.generator import generate
from .metrics import mean_ci
from .pipeline import dump_json, git_commit, make_run_id, run_pipeline

MAIN_METRICS = ["precision", "recall", "f1", "pr_auc", "fpr", "episode_recall", "incident_precision", "event_f1",
                "detection_delay_mean_h", "legit_event_flag_rate", "rca_top1", "rca_top3",
                "rca_top1_cause_balanced", "shap_rca_top1", "shap_rca_top3", "stability_top1_agreement",
                "stability_top3_jaccard", "remediation_action_accuracy", "remediation_actionable_precision",
                "simulated_saved_credits", "saved_pct_of_injected", "naive_sum_credits_DO_NOT_REPORT",
                "fit_s", "score_s", "explain_s", "n_incidents", "n_episodes"]

ABLATIONS = {
    "cahd_full": {},
    "no_context": {"use_context": False},
    "no_materiality_gate": {"use_materiality": False},
    "no_structural_evidence": {"use_structural": False},
    "no_ewma_persistence": {"use_ewma": False},
    "no_cost_gate": {"use_gate": False, "use_materiality": False},
}


def _flat(run_id, gen, seed, metrics, extra=None):
    rows = []
    for det, m in metrics.items():
        r = dict(run_id=run_id, generator=gen, seed=seed, detector=det, **(extra or {}))
        r.update({k: m.get(k) for k in MAIN_METRICS})
        rows.append(r)
    return rows


def _per_cause(run_id, gen, seed, metrics):
    rows = []
    for det, m in metrics.items():
        for c, v in (m.get("per_cause_recall") or {}).items():
            rows.append(dict(run_id=run_id, generator=gen, seed=seed, detector=det, cause=c, recall=v,
                             n=m["per_cause_n"][c], rca_top1=(m.get("rca_per_cause_top1") or {}).get(c)))
    return rows


def summarise(df: pd.DataFrame, by=("generator", "detector"), metrics=None) -> pd.DataFrame:
    metrics = metrics or [m for m in MAIN_METRICS if m in df.columns]
    out = []
    for key, g in df.groupby(list(by)):
        row = dict(zip(by, key if isinstance(key, tuple) else (key,)))
        row["n_seeds"] = g.seed.nunique()
        for m in metrics:
            v = pd.to_numeric(g[m], errors="coerce").values
            mu, lo, hi = mean_ci(v)
            row[m] = mu
            row[f"{m}_ci_lo"], row[f"{m}_ci_hi"] = lo, hi
        out.append(row)
    return pd.DataFrame(out)


def run_benchmark(seeds, generators, out_dir: Path, quick=False, config_path=None, log=print) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = load_config(config_path)
    t0 = time.perf_counter()
    rows, pc, runs = [], [], []
    for gen in generators:
        for seed in seeds:
            cfg = load_config(config_path)
            cfg.data.seed, cfg.data.generator = seed, gen
            cfg.output_dir = str(out_dir / "runs")
            ts = time.perf_counter()
            r = run_pipeline(cfg.validate(), persist=(seed == seeds[0]))
            rows += _flat(r["run_id"], gen, seed, r["metrics"])
            pc += _per_cause(r["run_id"], gen, seed, r["metrics"])
            runs.append(dict(run_id=r["run_id"], generator=gen, seed=seed, runtime_s=time.perf_counter() - ts,
                             n_queries=r["manifest"]["n_queries"], n_episodes=r["manifest"]["n_episodes"],
                             n_test_episodes=r["manifest"]["n_test_episodes"],
                             dataset_hashes=json.dumps(r["manifest"]["dataset_hashes"], sort_keys=True)))
            log(f"[benchmark] {gen} seed={seed} done in {runs[-1]['runtime_s']:.1f}s")
            pd.DataFrame(rows).to_csv(out_dir / "per_seed_metrics.csv", index=False)
    per_seed = pd.DataFrame(rows)
    per_seed.to_csv(out_dir / "per_seed_metrics.csv", index=False)
    pd.DataFrame(pc).to_csv(out_dir / "per_cause_metrics.csv", index=False)
    pd.DataFrame(runs).to_csv(out_dir / "run_registry.csv", index=False)
    summarise(per_seed).to_csv(out_dir / "summary.csv", index=False)
    pcs = pd.DataFrame(pc)
    if len(pcs):
        agg = pcs.groupby(["generator", "detector", "cause"]).agg(recall=("recall", "mean"), n=("n", "sum"),
                                                                   rca_top1=("rca_top1", "mean")).reset_index()
        agg.to_csv(out_dir / "per_cause_summary.csv", index=False)
    paired = paired_comparison(per_seed)
    paired.to_csv(out_dir / "paired_vs_cahd.csv", index=False)

    if not quick:
        ablation(seeds, out_dir, config_path, log)
        sensitivity(seeds[:5], out_dir, config_path, log)
        stress(out_dir, config_path, log)
    manifest = dict(scar_version=__version__, git_commit=git_commit(), seeds=list(seeds),
                    generators=list(generators), base_config=base.to_dict(), quick=quick,
                    created_utc=datetime.now(timezone.utc).isoformat(), wall_s=time.perf_counter() - t0,
                    disclaimer="Synthetic benchmark; credits and savings are simulated.")
    dump_json(manifest, out_dir / "benchmark_manifest.json")
    return out_dir


def paired_comparison(per_seed: pd.DataFrame, metrics=("f1", "pr_auc", "episode_recall", "incident_precision",
                                                         "rca_top1")) -> pd.DataFrame:
    """Per-seed paired differences (CAHD - baseline) with bootstrap CI and sign-test counts."""
    rows = []
    for gen, g in per_seed.groupby("generator"):
        piv = {m: g.pivot(index="seed", columns="detector", values=m) for m in metrics}
        for base in [d for d in g.detector.unique() if d != "cahd"]:
            for m in metrics:
                p = piv[m]
                if "cahd" not in p or base not in p:
                    continue
                d = (pd.to_numeric(p["cahd"]) - pd.to_numeric(p[base])).dropna()
                mu, lo, hi = mean_ci(d.values)
                rows.append(dict(generator=gen, baseline=base, metric=m, mean_diff=mu, ci_lo=lo, ci_hi=hi,
                                 cahd_wins=int((d > 0).sum()), ties=int((d == 0).sum()), losses=int((d < 0).sum()),
                                 n=len(d)))
    return pd.DataFrame(rows)


def ablation(seeds, out_dir, config_path, log=print):
    rows = []
    for gen in ["primary", "alternative"]:
        for seed in seeds:
            cfg = load_config(config_path)
            cfg.data.seed, cfg.data.generator = seed, gen
            ds = generate(cfg.data)
            for name, params in ABLATIONS.items():
                r = run_pipeline(cfg, dataset=ds, persist=False, detectors=["cahd"], with_shap=False,
                                 stability=False, detector_params={"cahd": params})
                m = r["metrics"]["cahd"]
                rows.append(dict(generator=gen, seed=seed, variant=name, **{k: m.get(k) for k in MAIN_METRICS}))
            # fairness probe: seasonal baseline given the same materiality gate idea is not a separate
            # detector; instead CAHD with only gate+materiality (no context, structural, ewma)
            r = run_pipeline(cfg, dataset=ds, persist=False, detectors=["cahd"], with_shap=False, stability=False,
                             detector_params={"cahd": {"use_context": False, "use_structural": False,
                                                       "use_ewma": False}})
            m = r["metrics"]["cahd"]
            rows.append(dict(generator=gen, seed=seed, variant="seasonal_plus_gates_only",
                             **{k: m.get(k) for k in MAIN_METRICS}))
            log(f"[ablation] {gen} seed={seed}")
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "ablation_per_seed.csv", index=False)
    summarise(df.rename(columns={"variant": "detector"}), by=("generator", "detector")).to_csv(
        out_dir / "ablation_summary.csv", index=False)


def sensitivity(seeds, out_dir, config_path, log=print):
    """(a) threshold multiplier, (b) anomaly magnitude, (c) telemetry gap rate; primary generator."""
    rows = []
    for seed in seeds:
        for mult in [0.8, 0.9, 1.0, 1.1, 1.25]:
            cfg = load_config(config_path)
            cfg.data.seed, cfg.detect.threshold_multiplier = seed, mult
            ds = generate(cfg.data) if mult == 0.8 else ds
            r = run_pipeline(cfg, dataset=ds, persist=False, with_shap=False, stability=False, explain_all=False)
            for det, m in r["metrics"].items():
                rows.append(dict(experiment="threshold_multiplier", value=mult, seed=seed, detector=det,
                                 **{k: m.get(k) for k in MAIN_METRICS}))
        for mag in [0.5, 0.75, 1.0, 1.5]:
            cfg = load_config(config_path)
            cfg.data.seed, cfg.data.anomaly_magnitude = seed, mag
            r = run_pipeline(cfg.validate(), persist=False, with_shap=False, stability=False, explain_all=False)
            for det, m in r["metrics"].items():
                rows.append(dict(experiment="anomaly_magnitude", value=mag, seed=seed, detector=det,
                                 **{k: m.get(k) for k in MAIN_METRICS}))
        for gap in [0.0, 0.02, 0.05, 0.1]:
            cfg = load_config(config_path)
            cfg.data.seed, cfg.data.telemetry_gap_rate = seed, gap
            r = run_pipeline(cfg.validate(), persist=False, with_shap=False, stability=False, explain_all=False)
            for det, m in r["metrics"].items():
                rows.append(dict(experiment="telemetry_gap_rate", value=gap, seed=seed, detector=det,
                                 **{k: m.get(k) for k in MAIN_METRICS}))
        log(f"[sensitivity] seed={seed}")
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "sensitivity_per_seed.csv", index=False)
    s = df.groupby(["experiment", "value", "detector"])[["f1", "pr_auc", "episode_recall", "incident_precision",
                                                         "fpr"]].mean().reset_index()
    s.to_csv(out_dir / "sensitivity_summary.csv", index=False)


def stress(out_dir, config_path, log=print):
    """Scalability: wall time vs number of warehouses and days (single seed, all detectors)."""
    rows = []
    for wh, days in [(10, 90), (20, 90), (40, 90), (80, 90), (20, 180), (20, 365)]:
        cfg = load_config(config_path)
        cfg.data.seed, cfg.data.warehouses, cfg.data.days = 42, wh, days
        t0 = time.perf_counter()
        ds = generate(cfg.data)
        t_gen = time.perf_counter() - t0
        r = run_pipeline(cfg.validate(), dataset=ds, persist=False, with_shap=False, stability=False,
                         explain_all=True)
        for det, m in r["metrics"].items():
            rows.append(dict(warehouses=wh, days=days, n_queries=len(ds.queries), n_hours=len(ds.metering),
                             detector=det, generate_s=t_gen, fit_s=m["fit_s"], score_s=m["score_s"],
                             explain_s=m.get("explain_s"), f1=m["f1"], pr_auc=m["pr_auc"],
                             episode_recall=m["episode_recall"]))
        log(f"[stress] warehouses={wh} days={days} queries={len(ds.queries)}")
    pd.DataFrame(rows).to_csv(out_dir / "scalability.csv", index=False)


__all__ = ["run_benchmark", "summarise", "paired_comparison", "make_run_id"]
