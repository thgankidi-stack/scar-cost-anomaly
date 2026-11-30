"""Generate publication figures (PNG + SVG) from persisted benchmark artifacts.

    python scripts/make_figures.py

Each figure has a JSON sidecar listing the exact source files it was drawn from.
Figure 1 (architecture) is a schematic, not an experimental result.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402
from sklearn.metrics import precision_recall_curve  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
B = ROOT / "results" / "benchmark"
OUT = ROOT / "figures"
OUT.mkdir(exist_ok=True)
DETS = ["static_threshold", "rolling_mad", "seasonal", "isolation_forest", "cahd"]
LBL = {"static_threshold": "Static", "rolling_mad": "Rolling MAD", "seasonal": "Seasonal",
       "isolation_forest": "Isolation Forest", "cahd": "CAHD"}
COL = dict(zip(DETS, ["#9e9e9e", "#64b5f6", "#1976d2", "#ffb74d", "#c62828"]))
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "savefig.dpi": 200, "font.family": "DejaVu Sans"})


def save(fig, name, sources, note=""):
    fig.tight_layout()
    fig.savefig(OUT / f"{name}.png", bbox_inches="tight")
    fig.savefig(OUT / f"{name}.svg", bbox_inches="tight")
    plt.close(fig)
    (OUT / f"{name}.json").write_text(json.dumps({"figure": name, "sources": [str(s) for s in sources],
                                                  "note": note}, indent=2))
    print("wrote", name)


def fig_architecture():
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.axis("off")
    boxes = [
        (0.02, 0.62, "Telemetry sources", "synthetic generator\n(offline), or 6\nACCOUNT_USAGE views\n(query, metering,\nattribution, load,\ntask, events)"),
        (0.22, 0.62, "Ingestion + features", "hourly grid per warehouse\nmissing-telemetry flags\nbusiness "
         "calendar\nleakage guard (no labels)"),
        (0.42, 0.62, "Detectors", "Static threshold\nRolling MAD\nSeasonal robust z\nIsolation Forest\nCAHD"),
        (0.62, 0.62, "Explainability", "driver robust z-scores\nsignature cause ranking\nSHAP (IForest)\n"
         "evidence + missing evidence"),
        (0.82, 0.62, "Remediation (DRY_RUN)", "policy catalogue\nrisk / context / dependency\nchecks, audit "
         "trail\nexecution refused"),
        (0.32, 0.08, "Evaluation", "chronological splits, VALIDATION\nthreshold calibration, TEST metrics,\nRCA "
         "accuracy, de-duplicated savings"),
        (0.62, 0.08, "Reporting", "run store + manifests, CLI,\nStreamlit dashboard, figures"),
    ]
    for x, y, t, b in boxes:
        ax.add_patch(FancyBboxPatch((x, y), 0.17, 0.33, boxstyle="round,pad=0.01", fc="#eef3fb", ec="#1976d2"))
        ax.text(x + 0.085, y + 0.29, t, ha="center", va="center", weight="bold", fontsize=8.5)
        ax.text(x + 0.085, y + 0.13, b, ha="center", va="center", fontsize=7)
    for x in [0.19, 0.39, 0.59, 0.79]:
        ax.annotate("", xy=(x + 0.03, 0.78), xytext=(x, 0.78), arrowprops=dict(arrowstyle="->"))
    ax.annotate("", xy=(0.41, 0.41), xytext=(0.5, 0.61), arrowprops=dict(arrowstyle="->", color="grey"))
    ax.annotate("", xy=(0.70, 0.41), xytext=(0.9, 0.61), arrowprops=dict(arrowstyle="->", color="grey"))
    ax.text(0.5, 0.48, "ground truth used only here", fontsize=7, color="grey", ha="center")
    save(fig, "fig01_architecture", ["src/scar/**"], "Schematic of implemented modules (not a result).")


def fig_comparison(summary):
    mets = ["f1", "pr_auc", "episode_recall", "incident_precision", "rca_top1"]
    names = ["F1 (hour)", "PR-AUC", "Episode recall", "Incident precision", "RCA top-1"]
    gens = list(summary.generator.unique())
    fig, axes = plt.subplots(1, len(gens), figsize=(11, 3.6), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, g in zip(axes, gens):
        s = summary[summary.generator == g].set_index("detector").reindex(DETS)
        x = np.arange(len(mets))
        for i, d in enumerate(DETS):
            mu = s.loc[d, mets].astype(float).values
            lo = mu - s.loc[d, [f"{m}_ci_lo" for m in mets]].astype(float).values
            hi = s.loc[d, [f"{m}_ci_hi" for m in mets]].astype(float).values - mu
            ax.bar(x + (i - 2) * 0.16, mu, 0.16, yerr=[lo, hi], capsize=1.5, color=COL[d], label=LBL[d])
        ax.set_xticks(x, names, rotation=20)
        ax.set_title(f"{g} generator (n={int(s.n_seeds.max())} seeds)")
        ax.set_ylim(0, 1.05)
    axes[0].legend(fontsize=7, ncol=2)
    save(fig, "fig02_method_comparison", [B / "summary.csv"], "Mean and 95% percentile-bootstrap CI over seeds.")


def _run_dir(gen="PRI"):
    c = sorted((B / "runs").glob(f"{gen}-S42-*"))
    return c[0] if c else None


def fig_pr_and_confusion():
    d = _run_dir()
    if d is None:
        return
    sc = pd.read_parquet(d / "scores.parquet")
    lab = pd.read_parquet(d / "ground_truth" / "labels.parquet")
    te = (sc.split == "TEST").values
    y = lab.is_anomaly.values[te].astype(bool)
    fig, ax = plt.subplots(figsize=(4.6, 3.8))
    for det in DETS:
        s = sc[f"{det}_score"].values[te]
        ok = ~np.isnan(s)
        p, r, _ = precision_recall_curve(y[ok], s[ok])
        ax.plot(r, p, color=COL[det], label=LBL[det], lw=1.3)
    ax.axhline(y.mean(), ls=":", color="k", lw=0.8, label="prevalence")
    ax.set_xlabel("recall")
    ax.set_ylabel("precision")
    ax.set_title(f"Hour-level PR curves, TEST ({d.name})")
    ax.legend(fontsize=7)
    save(fig, "fig03_pr_curves_seed42", [d / "scores.parquet", d / "ground_truth/labels.parquet"])
    fig, axes = plt.subplots(1, 5, figsize=(11, 2.5))
    for ax, det in zip(axes, DETS):
        s = sc[f"{det}_score"].values[te]
        ok = ~np.isnan(s)
        p_ = sc[f"{det}_flag"].values[te].astype(bool)[ok]
        t_ = y[ok]
        cm = np.array([[(~p_ & ~t_).sum(), (p_ & ~t_).sum()], [(~p_ & t_).sum(), (p_ & t_).sum()]])
        ax.imshow(np.log1p(cm), cmap="Blues")
        for i in range(2):
            for j in range(2):
                ax.text(j, i, f"{cm[i, j]:,}", ha="center", va="center", fontsize=8)
        ax.set_xticks([0, 1], ["pred normal", "pred anomaly"], fontsize=7)
        ax.set_yticks([0, 1], ["normal", "anomaly"], fontsize=7)
        ax.set_title(LBL[det], fontsize=8)
    save(fig, "fig04_confusion_matrices_seed42", [d / "scores.parquet"], "TEST hours, seed 42, primary.")


def fig_per_cause(pcs):
    for g in pcs.generator.unique():
        p = pcs[pcs.generator == g].pivot_table(index="cause", columns="detector", values="recall")[DETS]
        fig, ax = plt.subplots(figsize=(6.4, 3.8))
        im = ax.imshow(p.values, cmap="RdYlGn", vmin=0, vmax=1, aspect="auto")
        ax.set_xticks(range(len(DETS)), [LBL[d] for d in DETS], rotation=20)
        ax.set_yticks(range(len(p)), p.index, fontsize=7)
        for i in range(p.shape[0]):
            for j in range(p.shape[1]):
                ax.text(j, i, f"{p.values[i, j]:.2f}", ha="center", va="center", fontsize=7)
        fig.colorbar(im, ax=ax, fraction=0.03)
        ax.set_title(f"Episode recall per cause ({g}, mean over seeds)")
        save(fig, f"fig05_per_cause_recall_{g}", [B / "per_cause_summary.csv"])


def fig_ablation(ab):
    mets = ["f1", "pr_auc", "episode_recall", "incident_precision", "legit_event_flag_rate"]
    order = ["cahd_full", "no_context", "no_materiality_gate", "no_structural_evidence", "no_ewma_persistence",
             "no_cost_gate", "seasonal_plus_gates_only"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6), sharey=True)
    for ax, g in zip(axes, ["primary", "alternative"]):
        s = ab[ab.generator == g].set_index("detector").reindex(order)
        x = np.arange(len(mets))
        for i, v in enumerate(order):
            ax.bar(x + (i - 3) * 0.11, s.loc[v, mets].astype(float).values, 0.11, label=v)
        ax.set_xticks(x, mets, rotation=15)
        ax.set_title(f"CAHD ablation ({g})")
    axes[0].legend(fontsize=6.5, ncol=2)
    save(fig, "fig06_ablation", [B / "ablation_summary.csv"])


def fig_sensitivity(se):
    exps = list(se.experiment.unique())
    fig, axes = plt.subplots(1, len(exps), figsize=(11, 3.2))
    for ax, e in zip(np.atleast_1d(axes), exps):
        s = se[se.experiment == e]
        for d in DETS:
            t = s[s.detector == d]
            ax.plot(t.value, t.f1, marker="o", ms=3, color=COL[d], label=LBL[d])
        ax.set_xlabel(e)
        ax.set_ylabel("hour-level F1")
    np.atleast_1d(axes)[0].legend(fontsize=7)
    save(fig, "fig07_sensitivity", [B / "sensitivity_summary.csv"], "Primary generator, mean over 5 seeds.")


def fig_scalability(sc):
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    s = sc[sc.days == 90]
    for d in DETS:
        t = s[s.detector == d]
        axes[0].plot(t.n_hours, t.fit_s + t.score_s, marker="o", ms=3, color=COL[d], label=LBL[d])
    axes[0].set_xlabel("warehouse-hours (90 days, 10-80 warehouses)")
    axes[0].set_ylabel("fit + score seconds")
    axes[0].legend(fontsize=7)
    g = sc.groupby(["warehouses", "days"]).agg(n_queries=("n_queries", "first"), gen=("generate_s", "first"))
    axes[1].plot(g.n_queries, g.gen, "o")
    for (w, dd), r in g.iterrows():
        axes[1].annotate(f"{w}wh/{dd}d", (r.n_queries, r.gen), fontsize=6)
    axes[1].set_xlabel("synthetic queries")
    axes[1].set_ylabel("generation seconds")
    save(fig, "fig08_scalability", [B / "scalability.csv"], "Single machine, single process.")


def fig_timeline(warehouse="WH008"):
    d = _run_dir()
    if d is None:
        return
    f = pd.read_parquet(d / "features.parquet")
    sc = pd.read_parquet(d / "scores.parquet")
    ep = pd.read_csv(d / "ground_truth" / "episodes.csv")
    t0 = f.loc[f.split == "TEST", "hour"].min()
    te = ep[ep.end_hour > t0]
    w = warehouse if warehouse in set(te.warehouse_id) else te.groupby("warehouse_id").size().idxmax()
    m = (f.warehouse_id == w) & (f.hour >= t0 - 24 * 2)
    fig, ax = plt.subplots(2, 1, figsize=(11, 4.2), sharex=True, gridspec_kw={"height_ratios": [3, 1.2]})
    ax[0].plot(f.hour[m], f.credits[m], lw=0.8, color="k", label="observed (simulated)")
    ax[0].plot(f.hour[m], sc.cahd_expected[m], lw=0.8, color=COL["cahd"], label="CAHD expected")
    for e in ep[(ep.warehouse_id == w) & (ep.end_hour > t0 - 24 * 2)].itertuples():
        ax[0].axvspan(e.start_hour, e.end_hour, color="red", alpha=0.12)
        ax[0].text(e.start_hour, f.credits[m].max() * 0.95, e.cause, fontsize=7, color="darkred")
    fl = sc.cahd_flag[m].astype(bool)
    ax[0].scatter(f.hour[m][fl], f.credits[m][fl], s=8, color=COL["cahd"], zorder=3, label="CAHD flag")
    ax[0].axvline(t0, ls="--", color="grey", lw=0.8)
    ax[0].legend(fontsize=7)
    ax[0].set_ylabel("credits / h")
    ax[0].set_title(f"{w}: observed vs expected credits, TEST split (dashed: TEST start) ({d.name})")
    ax[1].plot(f.hour[m], sc.cahd_score[m], lw=0.8, color=COL["cahd"])
    ax[1].set_ylabel("CAHD score")
    ax[1].set_xlabel("hour")
    save(fig, "fig09_example_timeline", [d / "features.parquet", d / "scores.parquet", d / "ground_truth/episodes.csv"])


def fig_remediation(summary):
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.2))
    for g, mk in zip(summary.generator.unique(), ["o", "s"]):
        s = summary[summary.generator == g].set_index("detector").reindex(DETS)
        axes[0].bar(np.arange(5) + (0 if mk == "o" else 0.38), s.saved_pct_of_injected.astype(float), 0.38,
                    yerr=[s.saved_pct_of_injected - s.saved_pct_of_injected_ci_lo,
                          s.saved_pct_of_injected_ci_hi - s.saved_pct_of_injected], capsize=2, label=g)
        axes[1].bar(np.arange(5) + (0 if mk == "o" else 0.38), s.remediation_action_accuracy.astype(float), 0.38,
                    label=g)
    for ax, t in zip(axes, ["Simulated savings, % of injected TEST excess", "Recommendation correctness"]):
        ax.set_xticks(np.arange(5) + 0.19, [LBL[d] for d in DETS], rotation=15)
        ax.set_title(t)
        ax.legend(fontsize=7)
    save(fig, "fig10_remediation", [B / "summary.csv"], "Savings are simulated and de-duplicated.")


def main():
    fig_architecture()
    s = pd.read_csv(B / "summary.csv") if (B / "summary.csv").exists() else None
    if s is not None:
        fig_comparison(s)
        fig_remediation(s)
    fig_pr_and_confusion()
    fig_timeline()
    if (B / "per_cause_summary.csv").exists():
        fig_per_cause(pd.read_csv(B / "per_cause_summary.csv"))
    if (B / "ablation_summary.csv").exists():
        fig_ablation(pd.read_csv(B / "ablation_summary.csv"))
    if (B / "sensitivity_summary.csv").exists():
        fig_sensitivity(pd.read_csv(B / "sensitivity_summary.csv"))
    if (B / "scalability.csv").exists():
        fig_scalability(pd.read_csv(B / "scalability.csv"))


if __name__ == "__main__":
    main()
