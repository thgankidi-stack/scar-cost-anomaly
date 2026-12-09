"""Plan, measure, export and validate the replicated Snowflake collection on WSL."""
from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import random
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import pilot

DATA = pilot.HERE / "collection_data"
SEED = 20261207
CONDITIONS = [(policy, gap) for policy in (120, 300) for gap in (60, 210, 420)]


def schedule():
    rng = random.Random(SEED)
    runs = []
    for block in range(1, 4):
        order = CONDITIONS.copy()
        rng.shuffle(order)
        for policy, gap in order:
            runs.append(dict(run=len(runs) + 1, block=block, auto_suspend_s=policy, gap_s=gap))
    return dict(seed=SEED, workload_sha256=hashlib.sha256(pilot.workload_sql().encode()).hexdigest(), runs=runs)


@contextmanager
def collection_lock():
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "collection.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as err:
            raise pilot.PilotError("another collection command is active") from err
        yield


def paths():
    return DATA / "manifests", DATA / "exports"


def pin_plan(plan):
    path = DATA / "schedule.json"
    if path.exists():
        if json.loads(path.read_text()) != plan:
            raise pilot.PilotError("schedule or workload changed since the first attempt")
    else:
        pilot._write_manifest(path, plan)


def run_one(condition, execute, retry=False):
    run = condition["run"]
    manifests, _ = paths()
    args = SimpleNamespace(run=run, condition=condition, execute=execute, manifest_dir=manifests)
    if not execute:
        print(json.dumps(condition))
        return pilot.cmd_run(args)
    path = manifests / f"run{run}.json"
    if path.exists():
        record = json.loads(path.read_text())
        if record["status"] == "complete":
            raise pilot.PilotError(f"run {run} is complete")
        if not retry:
            raise pilot.PilotError(f"run {run} has an incomplete attempt. Review it and use --retry.")
    elif retry:
        raise pilot.PilotError(f"run {run} has no recorded attempt to retry")

    # Check every recorded window, including attempts archived by retries.
    hours = []
    for prior in sorted(manifests.rglob("run*.json")):
        record = json.loads(prior.read_text())
        if "window" in record:
            hours.append(pilot.parse_utc(record["window"]["window_end_utc"]))
        if "planned_hour_utc" in record:
            hours.append(pilot.next_hour(pilot.parse_utc(record["planned_hour_utc"])))
        if "failed_at_utc" in record:
            hours.append(pilot.next_hour(pilot.parse_utc(record["failed_at_utc"])))
    if hours:
        args.earliest_hour = max(hours)
        if pilot.next_hour(datetime.now(timezone.utc)) < args.earliest_hour:
            raise pilot.PilotError(f"next start would reuse a reserved hour. Wait until {pilot.utc(args.earliest_hour)}.")
    if retry:
        archive = manifests / "attempts" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        archive.mkdir(parents=True)
        path.rename(archive / path.name)
    return pilot.cmd_run(args)


def csv_rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def validate(plan):
    manifests, exports = paths()
    used_hours = set()
    report = []
    for condition in plan["runs"]:
        run = condition["run"]
        entry = dict(run=run, status="pending")
        report.append(entry)
        try:
            m = json.loads((manifests / f"run{run}.json").read_text())
            entry["status"] = m["status"]
            if m["status"] != "complete":
                continue
            folder = exports / f"run{run}"
            q, events, metering = [csv_rows(folder / f"{kind}.csv") for kind in
                                   ("query-history", "warehouse-events", "metering")]
            if m.get("condition") != condition:
                raise ValueError("manifest condition differs from schedule")
            if len(m["bursts"]) != pilot.BURSTS:
                raise ValueError("expected four manifest bursts")
            hour = pilot.parse_utc(m["window"]["window_start_utc"])
            end = pilot.parse_utc(m["window"]["window_end_utc"])
            if end != pilot.next_hour(hour) or hour in used_hours:
                raise ValueError("metering window must cover one unshared hour")
            used_hours.add(hour)
            for b in m["bursts"]:
                matches = [x for x in q if x["QUERY_ID"] == b["query_id"]]
                if (len(matches) != 1 or not b["result_check_ok"] or any(
                    matches[0][k] != v for k, v in {
                        "QUERY_TAG": b["query_tag"], "EXECUTION_STATUS": "SUCCESS",
                        "WAREHOUSE_NAME": m["warehouse"], "ROWS_PRODUCED": "32"}.items())):
                    raise ValueError(f"invalid query history for burst {b['burst']}")
            ids = {b["query_id"] for b in m["bursts"]}
            if len(ids) != pilot.BURSTS:
                raise ValueError("duplicate workload query ID in manifest")
            resumes = {x["QUERY_ID"] for x in events if x["EVENT_NAME"] == "RESUME_WAREHOUSE"
                       and x["EVENT_REASON"] == "WAREHOUSE_AUTORESUME" and x["EVENT_STATE"] == "STARTED"}
            if m["bursts"][0]["query_id"] not in resumes or resumes - ids:
                raise ValueError("initial resume missing or unrelated automatic resume present")
            final_end = pilot.parse_utc(m["bursts"][-1]["end_utc"])
            if not any(x["EVENT_NAME"] == "SUSPEND_WAREHOUSE" and x["EVENT_STATE"] == "STARTED"
                       and final_end <= pilot.parse_utc(x["TIMESTAMP"]) < end for x in events):
                raise ValueError("final warehouse suspension missing")
            if (len(metering) != 1 or pilot.parse_utc(metering[0]["START_TIME"]) != hour
                or pilot.parse_utc(metering[0]["END_TIME"]) != end
                or metering[0]["WAREHOUSE_NAME"] != m["warehouse"]
                or not metering[0]["CREDITS_USED_COMPUTE"]):
                raise ValueError("metering row does not match the manifest")
            entry.update(status="validated", between_burst_resumes=len(resumes) - 1,
                         compute_credits=metering[0]["CREDITS_USED_COMPUTE"])
        except FileNotFoundError:
            if entry["status"] == "complete":
                entry.update(status="awaiting_exports")
        except (ValueError, KeyError) as err:
            entry.update(status="review", reason=str(err))
    print(json.dumps(report, indent=2))
    return 0 if all(x["status"] == "validated" for x in report) else 3


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    sub.add_parser("validate")
    run = sub.add_parser("run")
    run.add_argument("--run", type=int, choices=range(1, 19), required=True, metavar="1–18")
    run.add_argument("--execute", action="store_true")
    run.add_argument("--retry", action="store_true")
    resume = sub.add_parser("resume")
    resume.add_argument("--execute", action="store_true")
    export = sub.add_parser("export")
    export.add_argument("kind", choices=sorted(pilot.EXPORTS))
    export.add_argument("--run", type=int, choices=range(1, 19), required=True, metavar="1–18")
    export.add_argument("--warehouse", default=pilot.EXPORT_WAREHOUSE)
    a = ap.parse_args(argv)
    plan = schedule()
    try:
        if a.cmd == "plan":
            print(json.dumps(plan, indent=2))
            return 0
        if a.cmd == "validate":
            return validate(plan)
        if a.cmd == "run" and not a.execute:
            return run_one(plan["runs"][a.run - 1], False)
        if a.cmd == "resume" and not a.execute:
            manifests, _ = paths()
            print("Outstanding runs:")
            for c in plan["runs"]:
                p = manifests / f"run{c['run']}.json"
                if not p.exists() or json.loads(p.read_text())["status"] != "complete":
                    print(json.dumps(c))
            return 0
        with collection_lock():
            pin_plan(plan)
            if a.cmd == "run":
                return run_one(plan["runs"][a.run - 1], True, a.retry)
            if a.cmd == "export":
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", a.warehouse):
                    raise pilot.PilotError("--warehouse must be a plain identifier")
                a.manifest_dir, a.export_dir = paths()
                return pilot.cmd_export(a)
            manifests, _ = paths()
            for c in plan["runs"]:
                p = manifests / f"run{c['run']}.json"
                if p.exists() and json.loads(p.read_text())["status"] == "complete":
                    continue
                result = run_one(c, True)
                if result:
                    return result
            return 0
    except (pilot.PilotError, pilot.SnowflakeUnavailable, OSError, ValueError) as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Check the manifest before retrying.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
