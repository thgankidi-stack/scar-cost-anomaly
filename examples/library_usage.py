"""Minimal library example: run the pipeline offline and print one explanation.

    python examples/library_usage.py
"""
import json

from scar.config import DataConfig, ScarConfig
from scar.evaluation.pipeline import run_pipeline

cfg = ScarConfig(data=DataConfig(days=42, warehouses=8, seed=1)).validate()
res = run_pipeline(cfg, persist=False, with_shap=False)
m = res["metrics"]["cahd"]
print(f"CAHD on {res['run_id']}: F1={m['f1']:.3f} PR-AUC={m['pr_auc']:.3f} "
      f"episode recall={m['episode_recall']:.2f} RCA top-1={m.get('rca_top1')}")
ex = res["artifacts"]["cahd"]["explanations"]
if ex:
    print(json.dumps({k: ex[0][k] for k in ["anomaly_id", "warehouse_id", "observed_credits", "expected_credits",
                                            "root_cause_candidates", "query_ids", "missing_evidence"]}, indent=2))
recs = res["artifacts"]["cahd"]["recs"]
if len(recs):
    print(recs[["anomaly_id", "action", "status", "rendered_sql"]].head().to_string(index=False))
