"""Markdown run reports."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

COLS = ["precision", "recall", "f1", "pr_auc", "fpr", "episode_recall", "incident_precision",
        "detection_delay_median_h", "legit_event_flag_rate", "rca_top1", "rca_top3",
        "remediation_action_accuracy", "simulated_saved_credits", "saved_pct_of_injected"]


def metrics_table(metrics: dict) -> pd.DataFrame:
    df = pd.DataFrame(metrics).T
    return df[[c for c in COLS if c in df.columns]].apply(pd.to_numeric, errors="coerce").round(3)


def write_run_report(run: dict) -> Path:
    m, man = run["metrics"], run["manifest"]
    t = metrics_table(m)
    lines = [f"# SCAR run report: {man['run_id']}", "",
             f"> {man['disclaimer']}", "",
             f"- SCAR version: {man['scar_version']} (git {man['git_commit']})",
             f"- Created (UTC): {man['created_utc']}",
             f"- Execution mode: {man['execution_mode']}",
             f"- Config hash: `{man['config_hash']}`",
             f"- Dataset hashes: `{man['dataset_hashes']}`",
             f"- Synthetic queries: {man['n_queries']:,}; anomaly episodes: {man['n_episodes']} "
             f"({man['n_test_episodes']} overlapping TEST)", "",
             "## TEST-split metrics", "", t.to_markdown() if hasattr(t, "to_markdown") else t.to_string(), "",
             "Anomaly scores are uncalibrated; root-cause evidence shares are not probabilities.", ""]
    for name, v in m.items():
        if v.get("per_cause_recall"):
            lines += [f"### {name}: per-cause episode recall", "",
                      pd.Series(v["per_cause_recall"]).round(3).to_frame("recall").to_markdown(), ""]
    p = run["dir"] / "REPORT.md"
    p.write_text("\n".join(lines))
    return p
