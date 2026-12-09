"""SCAR warehouse telemetry pilot: setup, measured runs and independent telemetry exports.

    python experiments/warehouse_telemetry_pilot/pilot.py check
    python experiments/warehouse_telemetry_pilot/pilot.py setup  [--execute]
    python experiments/warehouse_telemetry_pilot/pilot.py run --run {1,2} [--execute]
    python experiments/warehouse_telemetry_pilot/pilot.py export {query-history,warehouse-events,metering} --run {1,2}

Without --execute, `setup` and `run` only print the exact statements they would issue.
Each run starts on a fresh UTC hour from a confirmed SUSPENDED state, executes the workload
four times (210 s client-side wait after bursts 1-3), then waits for auto-suspend so the run's
warehouse-hour window covers the idle tail. Run 2 refuses to start in Run 1's hour.
Exports read the window from the run manifest and use a different warehouse (default
COMPUTE_WH) so they never add metering to SCAR_PILOT_XS_WH.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from scar.ingestion.snowflake_telemetry import SnowflakeUnavailable  # noqa: E402

CONNECTION = os.environ.get("SCAR_SNOWFLAKE_CONNECTION", "")
EXPECTED_ACCOUNT = os.environ.get("SCAR_EXPECTED_ACCOUNT", "")
WAREHOUSE = "SCAR_PILOT_XS_WH"
EXPORT_WAREHOUSE = "COMPUTE_WH"
AUTO_SUSPEND = {1: 120, 2: 300}
BURSTS = 4
WAIT_S = 210
STATEMENT_TIMEOUT_S = 120
LOGIN_TIMEOUT_S = 180       # OAuth browser sign-in timeout
START_OFFSET_S = 60          # start bursts this long after the hour boundary
SUSPEND_POLL_S = 10
SUSPEND_GRACE_S = 600        # auto-suspend is checked periodically; allow slack before giving up
MANIFEST_DIR = HERE / "manifests"
EXPORT_DIR = HERE / "exports"
EXPECTED_CONFIG = {"type": "STANDARD", "size": "X-Small", "auto_resume": "true", "generation": "2",
                   "resource_constraint": "STANDARD_GEN_2", "enable_query_acceleration": "false"}


class PilotError(RuntimeError):
    pass


# ---------------------------------------------------------------- pure helpers (unit tested)
def workload_sql() -> str:
    lines = [ln for ln in (HERE / "workload.sql").read_text().splitlines() if not ln.startswith("--")]
    return "\n".join(lines).strip().rstrip(";")


def query_tag(run: int, burst: int) -> str:
    return f"scar_pilot:run{run}:burst{burst}"


def utc(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def floor_hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def next_hour(ts: datetime) -> datetime:
    return floor_hour(ts) + timedelta(hours=1)


def ceil_hour(ts: datetime) -> datetime:
    return ts if ts == floor_hour(ts) else next_hour(ts)


def worst_case_duration_s(run: int, query_s: int = STATEMENT_TIMEOUT_S) -> int:
    """Upper bound from hour boundary to observed suspension."""
    return START_OFFSET_S + BURSTS * query_s + (BURSTS - 1) * WAIT_S + AUTO_SUSPEND[run] + SUSPEND_GRACE_S


def warehouse_window(hour_start: datetime, suspended_at: datetime) -> dict:
    end = ceil_hour(suspended_at)
    return dict(window_start_utc=utc(hour_start), window_end_utc=utc(end),
                window_hours=int((end - hour_start).total_seconds() // 3600))


def check_run_order(run: int, planned_hour: datetime, manifest_dir: Path | None = None) -> None:
    if run != 2:
        return
    p = (manifest_dir or MANIFEST_DIR) / "run1.json"
    if not p.exists():
        raise PilotError("Run 2 requires a completed run1.json manifest")
    m1 = json.loads(p.read_text())
    if m1.get("status") != "complete":
        raise PilotError(f"Run 1 manifest status is {m1.get('status')!r}, not 'complete'")
    if planned_hour < parse_utc(m1["window"]["window_end_utc"]):
        raise PilotError("Run 2 would start inside Run 1's warehouse-hour window")


def setup_sql() -> list[str]:
    body = "\n".join(ln for ln in (HERE / "setup_warehouse.sql").read_text().splitlines()
                     if not ln.lstrip().startswith("--"))
    return [s.strip() for s in body.split(";") if s.strip()]


def run_prep_sql(run: int, auto_suspend: int | None = None) -> list[str]:
    if auto_suspend is None:
        auto_suspend = AUTO_SUSPEND[run]
    return [f"USE WAREHOUSE {WAREHOUSE}",
            "SELECT CURRENT_ACCOUNT(), CURRENT_WAREHOUSE(), CURRENT_USER(), CURRENT_ROLE()",
            f"SHOW WAREHOUSES LIKE '{WAREHOUSE}'",
            f"ALTER WAREHOUSE {WAREHOUSE} SET AUTO_SUSPEND = {auto_suspend}",
            "ALTER SESSION SET USE_CACHED_RESULT = FALSE",
            f"ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = {STATEMENT_TIMEOUT_S}",
            "ALTER SESSION SET TIMEZONE = 'UTC'"]


EXPORTS = {
    "query-history": """
SELECT query_id, query_tag, warehouse_name, warehouse_size, warehouse_type, execution_status,
       start_time, end_time, total_elapsed_time, compilation_time, queued_provisioning_time,
       queued_overload_time, execution_time, bytes_scanned, rows_produced,
       credits_used_cloud_services, user_name, role_name
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE warehouse_name = %(wh)s AND start_time >= %(start)s AND start_time < %(end)s
ORDER BY start_time""",
    "warehouse-events": """
SELECT timestamp, warehouse_name, cluster_number, event_name, event_reason, event_state,
       size, cluster_count, user_name, role_name, query_id
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_EVENTS_HISTORY
WHERE warehouse_name = %(wh)s AND timestamp >= %(start)s AND timestamp < %(end)s
ORDER BY timestamp""",
    "metering": """
SELECT start_time, end_time, warehouse_name, credits_used, credits_used_compute,
       credits_used_cloud_services, credits_attributed_compute_queries
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE warehouse_name = %(wh)s AND start_time >= %(start)s AND start_time < %(end)s
ORDER BY start_time""",
}


def export_completeness(kind: str, rows: list[dict], manifest: dict) -> list[str]:
    """Return reasons the export looks incomplete (empty list = complete)."""
    problems = []
    if kind == "query-history":
        seen = {r["QUERY_ID"] for r in rows}
        missing = [b["query_id"] for b in manifest["bursts"] if b["query_id"] not in seen]
        if missing:
            problems.append(f"{len(missing)} burst query IDs not yet visible: {missing}")
    elif kind == "warehouse-events":
        last_end = parse_utc(manifest["bursts"][-1]["end_utc"])
        if not any(str(r["EVENT_NAME"]).startswith("SUSPEND") and _as_utc(r["TIMESTAMP"]) >= last_end
                   for r in rows):
            problems.append("no SUSPEND event after the last burst yet")
    elif kind == "metering":
        start = parse_utc(manifest["window"]["window_start_utc"])
        hours = {_as_utc(r["START_TIME"]) for r in rows}
        want = {start + timedelta(hours=i) for i in range(manifest["window"]["window_hours"])}
        if want - hours:
            problems.append(f"metering hours not yet visible: {sorted(utc(h) for h in want - hours)}")
    return problems


def _as_utc(v) -> datetime:
    if isinstance(v, datetime):
        return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
    return parse_utc(str(v))


# ---------------------------------------------------------------- Snowflake plumbing
def is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def open_sign_in_url(url: str) -> None:
    """open_external_browser_callback for OAUTH_AUTHORIZATION_CODE.

    The connector's native browser launcher opens File Explorer under WSL, so always print the
    URL and, on WSL, hand it to the Windows default browser as a single argv element (no shell).
    Set SCAR_PILOT_NO_BROWSER=1 to only print it."""
    print(f"\nOpen this URL to sign in to {CONNECTION} (waiting up to {LOGIN_TIMEOUT_S}s):\n{url}\n",
          file=sys.stderr, flush=True)
    if not url.startswith("https://") or os.environ.get("SCAR_PILOT_NO_BROWSER") == "1":
        return
    try:
        rundll = shutil.which("rundll32.exe") or "/mnt/c/WINDOWS/System32/rundll32.exe"
        if is_wsl() and Path(rundll).exists():
            subprocess.Popen([rundll, "url.dll,FileProtocolHandler", url],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url)
    except OSError as e:  # the printed URL still works
        print(f"(could not launch a browser: {e}; open the URL manually)", file=sys.stderr, flush=True)


def _connect(warehouse: str | None):
    if not CONNECTION or not EXPECTED_ACCOUNT:
        raise PilotError("Set SCAR_SNOWFLAKE_CONNECTION and SCAR_EXPECTED_ACCOUNT before connecting.")
    try:
        import snowflake.connector as sc
        conn = sc.connect(connection_name=CONNECTION, login_timeout=LOGIN_TIMEOUT_S,
                          open_external_browser_callback=open_sign_in_url)
    except ImportError as e:
        raise SnowflakeUnavailable("snowflake-connector-python not installed (pip install scar[snowflake])") from e
    except Exception as e:  # connector raises many types; normalise
        raise SnowflakeUnavailable(f"could not connect to Snowflake: {type(e).__name__}: {e}") from e
    cur = conn.cursor()
    if warehouse:
        cur.execute(f"USE WAREHOUSE {warehouse}")
    acct = cur.execute("SELECT CURRENT_ACCOUNT()").fetchone()[0]
    if acct != EXPECTED_ACCOUNT:
        conn.close()
        raise PilotError(f"CURRENT_ACCOUNT() returned {acct!r}, expected {EXPECTED_ACCOUNT!r}")
    return conn


def show_warehouse(cur) -> dict | None:
    cur.execute(f"SHOW WAREHOUSES LIKE '{WAREHOUSE}'")
    cols = [d[0].lower() for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    rows = [r for r in rows if r["name"] == WAREHOUSE]
    return rows[0] if rows else None


def config_summary(wh: dict) -> dict:
    keys = ["name", "state", "type", "size", "auto_suspend", "auto_resume", "min_cluster_count",
            "max_cluster_count", "scaling_policy", "resource_monitor", "generation", "resource_constraint",
            "enable_query_acceleration", "owner", "comment"]
    return {k: (None if wh.get(k) is None else str(wh.get(k))) for k in keys if k in wh}


def config_problems(wh: dict) -> list[str]:
    s = config_summary(wh)
    return [f"{k}={s.get(k)!r} (expected {v!r})" for k, v in EXPECTED_CONFIG.items()
            if str(s.get(k, "")).lower() != v.lower()]


def wait_until_suspended(cur, timeout_s: int, sleep=time.sleep, now=lambda: datetime.now(timezone.utc)):
    deadline = now() + timedelta(seconds=timeout_s)
    while True:
        wh = show_warehouse(cur)
        if wh and str(wh["state"]).upper() == "SUSPENDED":
            return now()
        if now() >= deadline:
            raise PilotError(f"{WAREHOUSE} not SUSPENDED after {timeout_s}s (state={wh and wh['state']})")
        sleep(SUSPEND_POLL_S)


def _write_manifest(path: Path, m: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=2, default=str))
    tmp.replace(path)


# ---------------------------------------------------------------- commands
def cmd_check(a) -> int:
    """Connection-only check: log in and run SELECT CURRENT_ACCOUNT(); no USE WAREHOUSE."""
    conn = _connect(None)
    conn.close()
    print(f"OK: connection {CONNECTION} -> CURRENT_ACCOUNT() = {EXPECTED_ACCOUNT}")
    return 0


def cmd_setup(a) -> int:
    if not a.execute:
        print(f"-- connection: {CONNECTION}; abort unless CURRENT_ACCOUNT() = '{EXPECTED_ACCOUNT}'")
        print("SELECT CURRENT_ACCOUNT();")
        for s in setup_sql():
            print(s + ";")
        print("-- the CREATE runs only if the SHOW returns no row; an existing warehouse is shown, not altered")
        return 0
    conn = _connect(None)
    try:
        cur = conn.cursor()
        wh = show_warehouse(cur)
        if wh:
            print(f"{WAREHOUSE} already exists; current configuration (unchanged):")
            print(json.dumps(config_summary(wh), indent=2))
            for p in config_problems(wh):
                print(f"  MISMATCH: {p}")
            return 2
        create = next(s for s in setup_sql() if s.upper().startswith("CREATE"))
        cur.execute(create)
        print(f"created {WAREHOUSE} (query {cur.sfqid})")
        print(json.dumps(config_summary(show_warehouse(cur)), indent=2))
        return 0
    finally:
        conn.close()


def cmd_run(a, sleep=time.sleep, now=lambda: datetime.now(timezone.utc)) -> int:
    run = a.run
    condition = getattr(a, "condition", None)
    auto_suspend = condition["auto_suspend_s"] if condition else AUTO_SUSPEND[run]
    gap = condition["gap_s"] if condition else WAIT_S
    manifest_dir = getattr(a, "manifest_dir", MANIFEST_DIR)
    prefix = f"scar_collection:run{run}" if condition else f"scar_pilot:run{run}"
    duration = START_OFFSET_S + BURSTS * (2 * STATEMENT_TIMEOUT_S) + (BURSTS - 1) * gap + auto_suspend + SUSPEND_GRACE_S
    work = workload_sql()
    if not a.execute:
        print(f"-- Run {run}: connection {CONNECTION}, abort unless CURRENT_ACCOUNT() = '{EXPECTED_ACCOUNT}'")
        print("-- abort unless SHOW shows " + " ".join(f"{k}={v}" for k, v in EXPECTED_CONFIG.items()))
        for s in run_prep_sql(run, auto_suspend):
            print(s + ";")
        print(f"-- confirm state=SUSPENDED via SHOW (ALTER WAREHOUSE {WAREHOUSE} SUSPEND first if it is running)")
        print(f"-- sleep until next UTC hour + {START_OFFSET_S}s"
              + ("; refuse if that hour is inside Run 1's window" if run == 2 else ""))
        for b in range(1, BURSTS + 1):
            print(f"ALTER SESSION SET QUERY_TAG = '{prefix}:burst{b}';")
            print(work + ";" if b == 1 else f"-- (workload.sql again, burst {b})")
            if b < BURSTS:
                print(f"-- client sleep {gap}s after completion")
        print("ALTER SESSION UNSET QUERY_TAG;")
        print(f"-- poll SHOW WAREHOUSES every {SUSPEND_POLL_S}s until SUSPENDED "
              f"(AUTO_SUSPEND={auto_suspend}s, give up after +{SUSPEND_GRACE_S}s)")
        print(f"-- manifest: {manifest_dir / f'run{run}.json'}; worst-case span {duration}s")
        return 0

    manifest_dir.mkdir(parents=True, exist_ok=True)
    path = manifest_dir / f"run{run}.json"
    if path.exists():
        raise PilotError(f"{path} already exists; move it aside to repeat Run {run}")
    if duration >= 3600:
        raise PilotError("worst-case run duration does not fit in one warehouse-hour")
    conn = _connect(None)
    try:
        cur = conn.cursor()
        prep = run_prep_sql(run, auto_suspend)
        cur.execute(prep[0])
        acct, cur_wh, user, role = cur.execute(prep[1]).fetchone()
        if acct != EXPECTED_ACCOUNT or cur_wh != WAREHOUSE:
            raise PilotError(f"context check failed: account={acct}, warehouse={cur_wh}")
        wh = show_warehouse(cur)
        if not wh:
            raise PilotError(f"{WAREHOUSE} does not exist; run `pilot.py setup --execute` first")
        if config_problems(wh):
            raise PilotError(f"unexpected warehouse config: {config_problems(wh)}")
        config_before = config_summary(wh)
        for s in prep[3:]:
            cur.execute(s)
        if str(wh["state"]).upper() != "SUSPENDED":
            cur.execute(f"ALTER WAREHOUSE {WAREHOUSE} SUSPEND")
        wait_until_suspended(cur, SUSPEND_GRACE_S, sleep, now)
        hour = next_hour(now())
        if condition:
            if hour < getattr(a, "earliest_hour", hour):
                raise PilotError("next UTC hour overlaps a previously recorded collection window")
        else:
            check_run_order(run, hour)
        m = dict(run=run, status="waiting_for_hour", connection=CONNECTION, account=acct, user=user, role=role,
                 warehouse=WAREHOUSE, auto_suspend_s=auto_suspend, wait_between_bursts_s=gap,
                 statement_timeout_s=STATEMENT_TIMEOUT_S, use_cached_result=False,
                 warehouse_generation=config_before.get("generation"),
                 resource_constraint=config_before.get("resource_constraint"),
                 enable_query_acceleration=config_before.get("enable_query_acceleration"),
                 config_before=config_before, config_at_start=config_summary(show_warehouse(cur)),
                 planned_hour_utc=utc(hour), bursts=[])
        if condition:
            m["condition"] = condition
        _write_manifest(path, m)
        print(f"Run {run}: warehouse suspended; waiting until {utc(hour + timedelta(seconds=START_OFFSET_S))}")
        while (remaining := (hour + timedelta(seconds=START_OFFSET_S) - now()).total_seconds()) > 0:
            sleep(min(remaining, 30))
        state_at_start = str(show_warehouse(cur)["state"]).upper()
        if state_at_start != "SUSPENDED":
            raise PilotError(f"{WAREHOUSE} is {state_at_start} at the hour boundary; something else used it")
        if condition and (now() >= next_hour(hour) or int(show_warehouse(cur)["auto_suspend"]) != auto_suspend):
            raise PilotError("warehouse configuration or start window changed while waiting")
        m.update(status="running", confirmed_suspended_at_start_utc=utc(now()))
        _write_manifest(path, m)
        for b in range(1, BURSTS + 1):
            if condition and now() >= next_hour(hour):
                raise PilotError("measurement hour ended before all bursts were submitted")
            tag = f"{prefix}:burst{b}"
            cur.execute(f"ALTER SESSION SET QUERY_TAG = '{tag}'")
            start = now()
            cur.execute(work)
            rows = cur.fetchall()
            end = now()
            ok = len(rows) == 32 and sum(r[1] for r in rows) == 2_000_000
            m["bursts"].append(dict(run=run, burst=b, query_tag=tag, query_id=cur.sfqid, start_utc=utc(start),
                                    end_utc=utc(end), rows_returned=len(rows), result_check_ok=ok))
            _write_manifest(path, m)
            print(f"  burst {b}: {cur.sfqid} {utc(start)} -> {utc(end)}")
            if not ok:
                raise PilotError(f"burst {b} returned an unexpected result")
            if b < BURSTS:
                sleep(gap)
        cur.execute("ALTER SESSION UNSET QUERY_TAG")
        suspended = wait_until_suspended(cur, auto_suspend + SUSPEND_GRACE_S, sleep, now)
        m.update(status="complete", observed_suspended_utc=utc(suspended),
                 window=warehouse_window(hour, suspended),
                 note="Times are client UTC; observed_suspended_utc is the first SHOW poll seeing SUSPENDED. "
                      "Use the warehouse-events export for the server-side suspend time.")
        if m["window"]["window_hours"] != 1:
            m["warning"] = "run window spans more than one warehouse-hour"
        _write_manifest(path, m)
        print(f"Run {run} complete: window {m['window']['window_start_utc']} -> {m['window']['window_end_utc']}")
        return 0
    except (Exception, KeyboardInterrupt) as e:
        if path.exists():
            m = json.loads(path.read_text())
            if m.get("status") != "complete":
                m.update(status="failed", failed_at_utc=utc(now()), error=f"{type(e).__name__}: {e}")
                _write_manifest(path, m)
        raise
    finally:
        conn.close()


def cmd_export(a) -> int:
    if a.warehouse.upper() == WAREHOUSE:
        raise PilotError("exports must not use the pilot warehouse (would add metering to the measured hour)")
    manifest_dir = getattr(a, "manifest_dir", MANIFEST_DIR)
    m = json.loads((manifest_dir / f"run{a.run}.json").read_text())
    if m.get("status") != "complete":
        raise PilotError(f"run{a.run}.json status is {m.get('status')!r}; export needs a complete run")
    # plain UTC literals; the session TIMEZONE is set to UTC before the export query
    sql_ts = lambda s: parse_utc(s).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    params = dict(wh=WAREHOUSE, start=sql_ts(m["window"]["window_start_utc"]),
                  end=sql_ts(m["window"]["window_end_utc"]))
    conn = _connect(a.warehouse)
    try:
        cur = conn.cursor()
        cur.execute("ALTER SESSION SET TIMEZONE = 'UTC'")
        cur.execute(f"ALTER SESSION SET QUERY_TAG = 'scar_pilot:export:run{a.run}:{a.kind}'")  # choices-validated
        cur.execute(EXPORTS[a.kind], params)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        qid = cur.sfqid
    finally:
        conn.close()
    out = getattr(a, "export_dir", EXPORT_DIR) / f"run{a.run}"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f"{a.kind}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    problems = export_completeness(a.kind, rows, m)
    meta = dict(kind=a.kind, run=a.run, exported_utc=utc(datetime.now(timezone.utc)), query_id=qid,
                export_warehouse=a.warehouse, window=params, rows=len(rows), complete=not problems,
                problems=problems)
    (out / f"{a.kind}.meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))
    return 0 if not problems else 3   # 3 = ACCOUNT_USAGE latency; retry later


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    s = sub.add_parser("setup")
    s.add_argument("--execute", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--run", type=int, choices=[1, 2], required=True)
    r.add_argument("--execute", action="store_true")
    e = sub.add_parser("export")
    e.add_argument("kind", choices=sorted(EXPORTS))
    e.add_argument("--run", type=int, choices=[1, 2], required=True)
    e.add_argument("--warehouse", default=EXPORT_WAREHOUSE)
    a = ap.parse_args(argv)
    if a.cmd == "export" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", a.warehouse):
        ap.error("--warehouse must be a plain identifier")
    try:
        return {"check": cmd_check, "setup": cmd_setup, "run": cmd_run, "export": cmd_export}[a.cmd](a)
    except (PilotError, SnowflakeUnavailable) as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
