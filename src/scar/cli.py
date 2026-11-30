"""Command-line interface for SCAR.

    scar generate-data --days 90 --warehouses 20 --seed 42 [--generator primary|alternative] [--out DIR]
    scar detect --config config.yml [--seed N]
    scar explain --run-id RUN_ID
    scar remediate --run-id RUN_ID --dry-run
    scar report --run-id RUN_ID
    scar benchmark --seeds 42,43,... [--generators primary,alternative] [--quick]
    scar snowflake-telemetry --connection NAME [--days 14]     (optional, requires credentials)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from . import __version__
from .config import ConfigError, DataConfig, from_dict, load_config


def _out_dir(args, cfg=None):
    return Path(getattr(args, "output_dir", None) or (cfg.output_dir if cfg else "results/runs"))


def cmd_generate(args):
    from .synthetic.generator import generate
    from .evaluation.pipeline import dump_json
    cfg = DataConfig(days=args.days, warehouses=args.warehouses, seed=args.seed, generator=args.generator)
    from_dict({"data": cfg.__dict__})  # validation
    ds = generate(cfg)
    out = Path(args.out) / f"{args.generator}_seed{args.seed}"
    (out / "ground_truth").mkdir(parents=True, exist_ok=True)
    ds.warehouses.to_csv(out / "warehouses.csv", index=False)
    ds.calendar.to_csv(out / "business_calendar.csv", index=False)
    ds.queries.to_parquet(out / "query_history.parquet", index=False)
    ds.metering.to_parquet(out / "warehouse_metering.parquet", index=False)
    ds.labels.to_parquet(out / "ground_truth" / "labels.parquet", index=False)
    ds.episodes.to_csv(out / "ground_truth" / "episodes.csv", index=False)
    meta = {k: v for k, v in ds.meta.items() if not k.startswith("_")}
    dump_json(meta, out / "dataset_manifest.json")
    print(json.dumps({"out": str(out), "n_queries": meta["n_queries"], "n_episodes": meta["n_episodes"],
                      "hashes": meta["hashes"]}, indent=2))
    return 0


def _load_cfg(args):
    cfg = load_config(args.config)
    if getattr(args, "seed", None) is not None:
        cfg.data.seed = args.seed
    if getattr(args, "generator", None):
        cfg.data.generator = args.generator
    if getattr(args, "output_dir", None):
        cfg.output_dir = args.output_dir
    return cfg.validate()


def cmd_detect(args):
    from .evaluation.pipeline import run_pipeline
    cfg = _load_cfg(args)
    res = run_pipeline(cfg, persist=True, explain_all=False, with_shap=False, stability=False, stages=("detect",))
    rows = {k: {m: v.get(m) for m in ["threshold", "precision", "recall", "f1", "pr_auc", "fpr",
                                      "episode_recall", "n_incidents"]} for k, v in res["metrics"].items()}
    print(f"run_id: {res['run_id']}")
    print(pd.DataFrame(rows).T.round(3).to_string())
    return 0


def _reload(args):
    from .config import from_dict as fd
    from .evaluation.pipeline import load_run, prepare
    run = load_run(args.output_dir or "results/runs", args.run_id)
    cfg = fd(run["manifest"]["config"])
    ds, feats = prepare(cfg)
    if ds.meta["hashes"] != run["manifest"]["dataset_hashes"]:
        raise RuntimeError("regenerated dataset hashes differ from the run manifest; refusing to continue")
    return run, cfg, ds, feats


def cmd_explain(args):
    from .evaluation.pipeline import explain_stage
    run, cfg, ds, feats = _reload(args)
    m = explain_stage(run, cfg, ds, feats, with_shap=not args.no_shap)
    for k, v in m.items():
        print(f"{k:18s} incidents explained={v.get('n_explained')}  rca_top1={v.get('rca_top1')}  "
              f"rca_top3={v.get('rca_top3')}")
    return 0


def cmd_remediate(args):
    if not args.dry_run:
        print("error: SCAR v0.1 supports DRY_RUN only; pass --dry-run", file=sys.stderr)
        return 2
    from .evaluation.pipeline import remediate_stage
    run, cfg, ds, feats = _reload(args)
    m = remediate_stage(run, cfg, ds, feats)
    for k, v in m.items():
        print(f"{k:18s} recs={v.get('remediation_n')} action_accuracy={v.get('remediation_action_accuracy')} "
              f"simulated_saved_credits={v.get('simulated_saved_credits')}")
    print("NOTE: savings are SIMULATED on synthetic data; nothing was executed.")
    return 0


def cmd_report(args):
    from .reporting.report import write_run_report
    from .evaluation.pipeline import load_run
    run = load_run(args.output_dir or "results/runs", args.run_id)
    p = write_run_report(run)
    print(f"report written: {p}")
    return 0


def cmd_benchmark(args):
    from .evaluation.benchmark import run_benchmark
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    gens = [g.strip() for g in args.generators.split(",") if g.strip()]
    out = run_benchmark(seeds, gens, out_dir=Path(args.out), quick=args.quick, config_path=args.config)
    print(f"benchmark written to {out}")
    return 0


def cmd_snowflake(args):
    from .ingestion.snowflake_telemetry import collect_telemetry
    rep = collect_telemetry(connection_name=args.connection, days=args.days, out_dir=Path(args.out))
    print(json.dumps(rep, indent=2, default=str))
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="scar", description="SCAR - Snowflake Cost Anomaly and Remediation (research)")
    p.add_argument("--version", action="version", version=f"scar {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate-data", help="generate a deterministic synthetic dataset")
    g.add_argument("--days", type=int, default=90)
    g.add_argument("--warehouses", type=int, default=20)
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--generator", default="primary", choices=["primary", "alternative"])
    g.add_argument("--out", default="synthetic_data")
    g.set_defaults(fn=cmd_generate)
    d = sub.add_parser("detect", help="run all configured detectors on a synthetic dataset")
    d.add_argument("--config", default=None)
    d.add_argument("--seed", type=int, default=None)
    d.add_argument("--generator", default=None, choices=["primary", "alternative"])
    d.add_argument("--output-dir", default=None)
    d.set_defaults(fn=cmd_detect)
    for name, fn, hlp in [("explain", cmd_explain, "explain incidents of a run"),
                          ("remediate", cmd_remediate, "create DRY_RUN remediation recommendations"),
                          ("report", cmd_report, "write a markdown run report")]:
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--run-id", required=True)
        s.add_argument("--output-dir", default=None)
        if name == "remediate":
            s.add_argument("--dry-run", action="store_true")
        if name == "explain":
            s.add_argument("--no-shap", action="store_true")
        s.set_defaults(fn=fn)
    b = sub.add_parser("benchmark", help="multi-seed benchmark, ablations, sensitivity and stress tests")
    b.add_argument("--seeds", default="42,43,44,45,46,47,48,49,50,51")
    b.add_argument("--generators", default="primary,alternative")
    b.add_argument("--out", default="results/benchmark")
    b.add_argument("--config", default=None)
    b.add_argument("--quick", action="store_true", help="skip ablation/sensitivity/stress")
    b.set_defaults(fn=cmd_benchmark)
    s = sub.add_parser("snowflake-telemetry", help="collect ACCOUNT_USAGE telemetry (optional)")
    s.add_argument("--connection", default=None)
    s.add_argument("--days", type=int, default=14)
    s.add_argument("--out", default="results/snowflake")
    s.set_defaults(fn=cmd_snowflake)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ConfigError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
