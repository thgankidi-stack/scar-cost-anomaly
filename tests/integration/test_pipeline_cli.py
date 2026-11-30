import json
import subprocess
import sys

import pandas as pd
import pytest

from scar.cli import main
from scar.evaluation.pipeline import run_pipeline


def test_pipeline_metrics_ranges(small_run):
    for name, m in small_run["metrics"].items():
        for k in ["precision", "recall", "f1", "fpr", "episode_recall", "incident_precision"]:
            assert 0.0 <= m[k] <= 1.0, (name, k)
        assert m["n_episodes"] > 0


def test_pipeline_reproducible(small_cfg, small_ds):
    a = run_pipeline(small_cfg, dataset=small_ds, persist=False, with_shap=False, detectors=["cahd", "seasonal"])
    b = run_pipeline(small_cfg, dataset=small_ds, persist=False, with_shap=False, detectors=["cahd", "seasonal"])
    for n in ["cahd", "seasonal"]:
        for k in ["f1", "pr_auc", "rca_top1", "simulated_saved_credits"]:
            assert a["metrics"][n].get(k) == b["metrics"][n].get(k)


def test_cli_end_to_end(tmp_path):
    cfg = tmp_path / "c.yml"
    cfg.write_text(f"data:\n  days: 35\n  warehouses: 6\n  seed: 3\noutput_dir: {tmp_path / 'runs'}\n")
    assert main(["generate-data", "--days", "21", "--warehouses", "4", "--seed", "1", "--out",
                 str(tmp_path / "d")]) == 0
    assert (tmp_path / "d" / "primary_seed1" / "query_history.parquet").exists()
    assert main(["detect", "--config", str(cfg)]) == 0
    run_id = next((tmp_path / "runs").iterdir()).name
    od = str(tmp_path / "runs")
    assert main(["explain", "--run-id", run_id, "--output-dir", od, "--no-shap"]) == 0
    assert main(["remediate", "--run-id", run_id, "--output-dir", od]) == 2   # refuses without --dry-run
    assert main(["remediate", "--run-id", run_id, "--output-dir", od, "--dry-run"]) == 0
    assert main(["report", "--run-id", run_id, "--output-dir", od]) == 0
    rd = tmp_path / "runs" / run_id
    assert (rd / "REPORT.md").exists()
    recs = pd.read_csv(rd / "recommendations_cahd.csv")
    assert (recs["mode"] == "DRY_RUN").all() and (~recs.executed).all()
    assert main(["explain", "--run-id", "missing", "--output-dir", od]) == 2


def test_cli_invalid_config(tmp_path):
    p = tmp_path / "bad.yml"
    p.write_text("remediation:\n  mode: EXECUTE\n")
    assert main(["detect", "--config", str(p)]) == 2


def test_cli_entrypoint_installed():
    out = subprocess.run([sys.executable, "-m", "scar.cli", "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and "0.1.0" in out.stdout


def test_benchmark_quick(tmp_path):
    from scar.evaluation.benchmark import run_benchmark
    cfg = tmp_path / "c.yml"
    cfg.write_text("data:\n  days: 28\n  warehouses: 5\n")
    out = run_benchmark([1, 2], ["primary"], tmp_path / "b", quick=True, config_path=cfg, log=lambda *_: None)
    s = pd.read_csv(out / "summary.csv")
    assert set(s.detector) == {"static_threshold", "rolling_mad", "seasonal", "isolation_forest", "cahd"}
    assert (s.n_seeds == 2).all()
    assert json.loads((out / "benchmark_manifest.json").read_text())["seeds"] == [1, 2]
