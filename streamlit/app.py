"""SCAR research dashboard (Streamlit).

    python -m streamlit run streamlit/app.py --server.port 8000

Reads persisted artifacts only (results/benchmark, results/benchmark/runs/<run_id>,
results/snowflake). Every view states whether it shows SYNTHETIC or ACTUAL data.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import streamlit as st

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "results" / "benchmark"
RUNS = [BENCH / "runs", ROOT / "results" / "runs", ROOT / "results" / "example_run"]
SYN = "SYNTHETIC DATA - simulated credits, not Snowflake billing"
DET_ORDER = ["static_threshold", "rolling_mad", "seasonal", "isolation_forest", "cahd"]

st.set_page_config(page_title="SCAR research dashboard", layout="wide")


@st.cache_data
def read_csv(p: str):
    p = Path(p)
    return pd.read_csv(p) if p.exists() else None


@st.cache_data
def list_runs():
    out = []
    for base in RUNS:
        if base.exists():
            for d in sorted(base.iterdir()):
                if (d / "manifest.json").exists():
                    out.append(str(d))
    return out


@st.cache_data
def load_run(d: str):
    d = Path(d)
    man = json.loads((d / "manifest.json").read_text())
    met = json.loads((d / "metrics.json").read_text())
    feats = pd.read_parquet(d / "features.parquet")
    scores = pd.read_parquet(d / "scores.parquet")
    labels = pd.read_parquet(d / "ground_truth" / "labels.parquet")
    eps = pd.read_csv(d / "ground_truth" / "episodes.csv")
    return man, met, feats, scores, labels, eps


def banner(kind="synthetic"):
    if kind == "synthetic":
        st.info(f"**{SYN}.** Ground-truth labels are shown for evaluation only; detectors never see them.")
    else:
        st.warning("**ACTUAL Snowflake ACCOUNT_USAGE telemetry** from the research account (unlabelled).")


st.title("SCAR - Snowflake Cost Anomaly and Remediation (research dashboard)")
st.caption("Research software v0.1.0. Anomaly scores are uncalibrated; root-cause evidence shares are not "
           "probabilities; all remediation is DRY_RUN; savings are simulated.")

runs = list_runs()
summary = read_csv(str(BENCH / "summary.csv"))
if not runs:
    st.error("No persisted runs found. Run `scar benchmark` or `scar detect` first.")
    st.stop()

run_dir = st.sidebar.selectbox("Run", runs, format_func=lambda p: Path(p).name)
man, met, feats, scores, labels, eps = load_run(run_dir)
st.sidebar.markdown(f"**Generator:** {man['config']['data']['generator']}  \n**Seed:** {man['config']['data']['seed']}"
                    f"  \n**Queries:** {man['n_queries']:,}  \n**Episodes:** {man['n_episodes']} "
                    f"({man['n_test_episodes']} in TEST)  \n**git:** {man['git_commit']}")
dets = [d for d in DET_ORDER if f"{d}_score" in scores.columns]

tabs = st.tabs(["Overview", "Consumption trends", "Actual vs expected", "Model comparison", "Root causes",
                "Remediation", "Confusion matrices", "Experiments", "Run history", "Snowflake telemetry",
                "Limitations"])

with tabs[0]:
    banner()
    c = st.columns(4)
    c[0].metric("Warehouses", feats.warehouse_id.nunique())
    c[1].metric("Simulated days", int(feats.hour.max() + 1) // 24)
    c[2].metric("Synthetic queries", f"{man['n_queries']:,}")
    c[3].metric("Anomaly episodes", man["n_episodes"])
    t = pd.DataFrame(met).T.reindex(dets)
    cols = ["precision", "recall", "f1", "pr_auc", "fpr", "episode_recall", "incident_precision",
            "rca_top1", "rca_top3", "simulated_saved_credits"]
    st.subheader("TEST-split metrics for this run")
    st.dataframe(t[[c for c in cols if c in t]].apply(pd.to_numeric, errors="coerce").round(3),
                 use_container_width=True)

with tabs[1]:
    banner()
    daily = feats.assign(day=feats.hour // 24).groupby(["day", "industry"]).credits.sum().unstack()
    fig, ax = plt.subplots(figsize=(11, 3.6))
    daily.plot(ax=ax, lw=1.2)
    for s in ["VALIDATION", "TEST"]:
        h0 = feats.loc[feats.split == s, "hour"].min() / 24
        ax.axvline(h0, color="grey", ls="--", lw=0.8)
        ax.text(h0 + 0.3, ax.get_ylim()[1] * 0.95, s, fontsize=8, color="grey")
    ax.set_xlabel("day")
    ax.set_ylabel("simulated credits / day")
    ax.set_title("Daily simulated credits by industry")
    st.pyplot(fig)
    wh = feats.groupby(["warehouse_id", "workload_category"]).credits.sum().reset_index()
    st.dataframe(wh.sort_values("credits", ascending=False), use_container_width=True, height=260)

with tabs[2]:
    banner()
    test_eps = eps[eps.end_hour > feats.loc[feats.split == "TEST", "hour"].min()]
    default = test_eps.warehouse_id.iloc[0] if len(test_eps) else feats.warehouse_id.iloc[0]
    whs = sorted(feats.warehouse_id.unique())
    w = st.selectbox("Warehouse", whs, index=whs.index(default))
    det = st.selectbox("Detector", dets, index=dets.index("cahd") if "cahd" in dets else 0)
    m = (feats.warehouse_id == w).values
    f, s, lab = feats[m], scores[m], labels[m]
    lo = st.slider("Hour range", 0, int(feats.hour.max()), (int(feats.loc[feats.split == "VALIDATION", "hour"].min()),
                                                           int(feats.hour.max())))
    r = (f.hour >= lo[0]) & (f.hour <= lo[1])
    fig, ax = plt.subplots(2, 1, figsize=(11, 5.5), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    ax[0].plot(f.hour[r], f.credits[r], lw=0.9, label="observed (simulated)")
    ax[0].plot(f.hour[r], s[f"{det}_expected"][r], lw=0.9, label=f"expected ({det})")
    for e in eps[eps.warehouse_id == w].itertuples():
        ax[0].axvspan(e.start_hour, e.end_hour, color="red", alpha=0.12)
        ax[0].text(e.start_hour, ax[0].get_ylim()[1] * 0.9, e.cause, fontsize=7, color="darkred")
    ev = f.declared_event[r]
    ax[0].fill_between(f.hour[r], 0, f.credits[r].max(), where=ev, color="green", alpha=0.08,
                       label="declared business event")
    fl = s[f"{det}_flag"][r].astype(bool)
    ax[0].scatter(f.hour[r][fl], f.credits[r][fl], s=10, color="black", label="flagged", zorder=3)
    ax[0].legend(fontsize=7, loc="upper left")
    ax[0].set_ylabel("credits / hour")
    ax[1].plot(f.hour[r], s[f"{det}_score"][r], lw=0.8)
    ax[1].axhline(met[det]["threshold"], color="red", ls="--", lw=0.8)
    ax[1].set_ylabel("score")
    ax[1].set_xlabel("hour since start")
    st.pyplot(fig)
    st.caption("Red bands: ground-truth anomaly episodes. Green: declared legitimate events. Dashed line: "
               "threshold calibrated on VALIDATION.")

with tabs[3]:
    banner()
    if summary is not None:
        g = st.radio("Generator", sorted(summary.generator.unique()), horizontal=True)
        s = summary[summary.generator == g].set_index("detector").reindex(dets)
        mets = ["f1", "pr_auc", "episode_recall", "incident_precision", "rca_top1"]
        fig, ax = plt.subplots(figsize=(11, 3.8))
        x = np.arange(len(mets))
        wdt = 0.16
        for i, d in enumerate(s.index):
            mu = s.loc[d, mets].astype(float).values
            lo_ = mu - s.loc[d, [f"{m}_ci_lo" for m in mets]].astype(float).values
            hi_ = s.loc[d, [f"{m}_ci_hi" for m in mets]].astype(float).values - mu
            ax.bar(x + (i - 2) * wdt, mu, wdt, yerr=[lo_, hi_], capsize=2, label=d)
        ax.set_xticks(x, mets)
        ax.set_ylim(0, 1.05)
        ax.legend(fontsize=8, ncol=5)
        ax.set_title(f"Mean over {int(s.n_seeds.max())} seeds, 95% bootstrap CI ({g} generator)")
        st.pyplot(fig)
        show = ["n_seeds"] + [c for c in ["precision", "recall", "f1", "pr_auc", "fpr", "episode_recall",
                                          "incident_precision", "detection_delay_mean_h", "legit_event_flag_rate",
                                          "rca_top1", "rca_top3"] if c in s]
        st.dataframe(s[show].astype(float).round(3), use_container_width=True)
        pw = read_csv(str(BENCH / "paired_vs_cahd.csv"))
        if pw is not None:
            st.subheader("Paired per-seed differences (CAHD - baseline)")
            st.dataframe(pw[pw.generator == g].round(3), use_container_width=True, height=300)
    else:
        st.write("Benchmark summary not found.")

with tabs[4]:
    banner()
    det = st.selectbox("Detector ", dets, index=dets.index("cahd") if "cahd" in dets else 0)
    p = Path(run_dir) / f"explanations_{det}.json"
    inc = pd.read_csv(Path(run_dir) / f"incidents_{det}.csv")
    if p.exists():
        ex = json.loads(p.read_text())
        rows = [dict(anomaly_id=e["anomaly_id"], warehouse=e["warehouse_id"], start=e["start_hour"],
                     end=e["end_hour"], observed=e["observed_credits"], expected=e["expected_credits"],
                     score=e["anomaly_score"], top_cause=e["root_cause_candidates"][0]["cause"],
                     evidence_share=e["root_cause_candidates"][0]["evidence_share"]) for e in ex]
        t = pd.DataFrame(rows).merge(inc[["incident_id", "true_cause"]], left_on="anomaly_id",
                                     right_on="incident_id", how="left").drop(columns="incident_id")
        t["true_cause (ground truth)"] = t.pop("true_cause").fillna("none (false positive)")
        st.dataframe(t, use_container_width=True, height=280)
        sel = st.selectbox("Inspect incident", t.anomaly_id)
        e = next(x for x in ex if x["anomaly_id"] == sel)
        c1, c2 = st.columns(2)
        c1.markdown("**Ranked root-cause candidates** (evidence shares, not probabilities)")
        c1.dataframe(pd.DataFrame(e["root_cause_candidates"]))
        if e.get("shap_root_cause_candidates"):
            c1.markdown("**SHAP-based ranking (Isolation Forest)**")
            c1.dataframe(pd.DataFrame(e["shap_root_cause_candidates"]))
        c2.markdown("**Feature contributions** (mean positive robust z)")
        c2.bar_chart(pd.Series(e["feature_contributions"]))
        st.markdown("**Supporting operational evidence**")
        st.json(e["supporting_evidence"])
        st.markdown(f"**Evidence query IDs** ({e['query_id_semantics']}): {', '.join(e['query_ids']) or 'none'}")
        st.markdown(f"**Missing evidence:** {e['missing_evidence'] or 'none'}")
        st.caption(e["limitations"])
    else:
        st.write("No explanations persisted for this detector.")

with tabs[5]:
    banner()
    det = st.selectbox("Detector  ", dets, index=dets.index("cahd") if "cahd" in dets else 0)
    rp = Path(run_dir) / f"recommendations_{det}.csv"
    if rp.exists():
        r = pd.read_csv(rp)
        m = met[det]
        c = st.columns(4)
        c[0].metric("Recommendations", len(r))
        c[1].metric("Action accuracy", f"{m.get('remediation_action_accuracy', float('nan')):.2f}")
        c[2].metric("Simulated saved credits", f"{m.get('simulated_saved_credits', 0):.1f}")
        c[3].metric("% of injected excess (TEST)", f"{m.get('saved_pct_of_injected', 0):.1f}%")
        st.caption("Simulated savings use a per-(warehouse, hour) de-duplicated ledger. They are synthetic "
                   "estimates, not verified financial savings. Nothing was executed (mode = DRY_RUN).")
        st.bar_chart(r.status.value_counts())
        st.dataframe(r[["recommendation_id", "anomaly_id", "warehouse_id", "cause", "action", "risk", "status",
                        "rendered_sql", "rollback_sql", "checks"]], use_container_width=True, height=320)

with tabs[6]:
    banner()
    te = (feats.split == "TEST").values
    y = labels.is_anomaly.values[te].astype(bool)
    cols = st.columns(len(dets))
    for c, d in zip(cols, dets):
        ok = ~np.isnan(scores[f"{d}_score"].values[te])
        p_ = scores[f"{d}_flag"].values[te].astype(bool)[ok]
        t_ = y[ok]
        cm = np.array([[(~p_ & ~t_).sum(), (p_ & ~t_).sum()], [(~p_ & t_).sum(), (p_ & t_).sum()]])
        fig, ax = plt.subplots(figsize=(2.6, 2.4))
        ax.imshow(cm, cmap="Blues")
        for i in range(2):
            for j in range(2):
                ax.text(j, i, f"{cm[i, j]:,}", ha="center", va="center", fontsize=8)
        ax.set_xticks([0, 1], ["pred 0", "pred 1"], fontsize=7)
        ax.set_yticks([0, 1], ["true 0", "true 1"], fontsize=7)
        ax.set_title(d, fontsize=8)
        c.pyplot(fig)
    st.caption("Hour-level confusion matrices on the TEST split (hours with missing metering excluded).")

with tabs[7]:
    banner()
    ab = read_csv(str(BENCH / "ablation_summary.csv"))
    if ab is not None:
        st.subheader("CAHD ablation")
        st.dataframe(ab[["generator", "detector", "n_seeds", "f1", "pr_auc", "episode_recall", "incident_precision",
                         "legit_event_flag_rate", "rca_top1"]].round(3), use_container_width=True)
    se = read_csv(str(BENCH / "sensitivity_summary.csv"))
    if se is not None:
        st.subheader("Sensitivity (primary generator)")
        exp = st.selectbox("Experiment", se.experiment.unique())
        st.line_chart(se[se.experiment == exp].pivot(index="value", columns="detector", values="f1"))
    sc = read_csv(str(BENCH / "scalability.csv"))
    if sc is not None:
        st.subheader("Scalability")
        st.dataframe(sc.round(3), use_container_width=True, height=260)
    pc = read_csv(str(BENCH / "per_cause_summary.csv"))
    if pc is not None:
        st.subheader("Per-cause episode recall")
        st.dataframe(pc.pivot_table(index=["generator", "cause"], columns="detector", values="recall").round(2),
                     use_container_width=True)

with tabs[8]:
    reg = read_csv(str(BENCH / "run_registry.csv"))
    st.subheader("Benchmark run registry")
    if reg is not None:
        st.dataframe(reg, use_container_width=True)
    bm = BENCH / "benchmark_manifest.json"
    if bm.exists():
        st.json(json.loads(bm.read_text()))
    st.subheader("Selected run manifest")
    st.json(man)

with tabs[9]:
    banner("actual")
    tp = ROOT / "results" / "snowflake" / "telemetry_report.json"
    if tp.exists():
        rep = json.loads(tp.read_text())
        st.dataframe(pd.DataFrame(rep["views"]).T, use_container_width=True)
        st.write(f"Actual credits in the {rep['lookback_days']}-day window: "
                 f"{rep.get('actual_credits_in_window', float('nan')):.3f}")
        st.caption(rep["note"])
    else:
        st.write("No Snowflake telemetry collected (offline mode).")

with tabs[10]:
    lim = ROOT / "docs" / "LIMITATIONS.md"
    st.markdown(lim.read_text() if lim.exists() else "See docs/LIMITATIONS.md")
