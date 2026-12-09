# Warehouse telemetry pilot

This pilot measures how `AUTO_SUSPEND` affects the idle tail of a bursty workload on a dedicated
X-Small warehouse. It produces real Snowflake telemetry (query history, warehouse events and
hourly metering) for comparison with SCAR's simulated credits.

| | Run 1 | Run 2 |
|---|---|---|
| Warehouse | `SCAR_PILOT_XS_WH` (STANDARD, X-Small, auto-resume, created suspended) | same |
| Generation / QAS | Standard Gen2 (`STANDARD_GEN_2`), Query Acceleration disabled | same |
| `AUTO_SUSPEND` | 120 s | 300 s |
| Bursts | 4 × `workload.sql`, 210 s client-side wait after bursts 1–3 complete | same |
| Session | `USE_CACHED_RESULT = FALSE`, `STATEMENT_TIMEOUT_IN_SECONDS = 120`, `TIMEZONE = 'UTC'` | same |
| Query tag | `scar_pilot:run1:burst{1..4}` | `scar_pilot:run2:burst{1..4}` |
| Manifest | `manifests/run1.json` | `manifests/run2.json` |

The runner uses the profile set in `SCAR_SNOWFLAKE_CONNECTION`. Every command aborts unless `CURRENT_ACCOUNT()`
matches `SCAR_EXPECTED_ACCOUNT`. The runs select `SCAR_PILOT_XS_WH` explicitly and check `CURRENT_WAREHOUSE()`,
so the profile's default warehouse (`COMPUTE_WH`) is never used for measured queries.

If the configured connection uses OAuth authorization-code (browser) sign-in, so the connector's login timeout is
180 s (`LOGIN_TIMEOUT_S`). The connector's native browser launcher opens Windows File Explorer
under WSL instead of a browser, so `pilot.py` passes `open_external_browser_callback`. The callback
always prints the sign-in URL to stderr. On WSL it then opens the URL in the Windows default browser
via `rundll32.exe url.dll,FileProtocolHandler <url>`, with the URL passed as one argument and no
shell. Set `SCAR_PILOT_NO_BROWSER=1` to only print the URL.

Verify login before a run. `check` only connects and runs `SELECT CURRENT_ACCOUNT()`, with no
`USE WAREHOUSE`:

```bash
.venv/bin/python experiments/warehouse_telemetry_pilot/pilot.py check
``` A run aborts before any burst unless `SHOW WAREHOUSES` reports
`generation = 2`, `resource_constraint = STANDARD_GEN_2` and `enable_query_acceleration = false`.
The manifest records `warehouse_generation`, `resource_constraint` and `enable_query_acceleration`,
so warehouse metering is not mixed with a separate Query Acceleration charge.

## Files

- `workload.sql`: one burst (2M-row `GENERATOR` fixture, 32-segment aggregate).
- `setup_warehouse.sql`: the `SHOW` and `CREATE` used by `pilot.py setup`.
- `pilot.py`: `setup`, `run` and `export` commands. Without `--execute`, `setup` and `run` print the
  exact statements they would issue and do not connect.
- `manifests/`: one JSON file per run. Each burst records its run, burst number, query tag, query ID,
  UTC start and end times and a result check. The file also holds the warehouse configuration before
  and at start and the warehouse-hour window. It is rewritten after every burst, so a failed run
  leaves `status: failed` with the error.
- `exports/run{N}/{kind}.csv` and `.meta.json`: telemetry exports (see below).

## Warehouse-hour windows

- Each run first confirms the warehouse is `SUSPENDED`. If it is running, the script issues
  `ALTER WAREHOUSE … SUSPEND` and waits for the suspend.
- Burst 1 then starts at the next UTC hour plus 60 s. The script checks again at that point that the
  warehouse is still suspended.
- After burst 4, the script polls `SHOW WAREHOUSES` until auto-suspend is observed.
- The run's window is `[hour start, ceil_hour(observed suspend))`. Its worst case is 1,890 s for
  Run 1 and 2,070 s for Run 2 (120 s query timeouts plus 600 s suspend grace), so each run fits in
  one hour.
- Run 2 refuses to start unless `run1.json` is complete and Run 2's hour is at or after the end of
  Run 1's window. The two runs therefore never share a metering hour.
- A run is ~15 min (Run 1) or ~17 min (Run 2) of activity, plus up to 60 min of waiting for the
  hour boundary.

Keep `SCAR_PILOT_XS_WH` dedicated: anything else that runs on it during a window contaminates that
run's metering.

## Commands

Set up the environment once:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev,snowflake]"
P=experiments/warehouse_telemetry_pilot/pilot.py
```

Review the statements (offline):

```bash
.venv/bin/python $P setup
.venv/bin/python $P run --run 1
.venv/bin/python $P run --run 2
```

Create the warehouse. If it already exists, this prints its configuration and any mismatches, changes
nothing and exits with code 2:

```bash
.venv/bin/python $P setup --execute
```

Run the measured runs. They take long, so use `nohup`/`tmux`. Run 2 can start any time after Run 1
completes and waits for a fresh hour itself:

```bash
.venv/bin/python $P run --run 1 --execute
.venv/bin/python $P run --run 2 --execute
```

To repeat a run, move its manifest aside first. The script will not overwrite one.

## Exports

Each export is independent and can be retried without re-running the workload. It reads the window
from the manifest, binds warehouse and window as parameters, and runs on `COMPUTE_WH` (override with
`--warehouse`). It refuses `SCAR_PILOT_XS_WH`, because exporting on the pilot warehouse would add
metering to it.

```bash
.venv/bin/python $P export query-history    --run 1
.venv/bin/python $P export warehouse-events --run 1
.venv/bin/python $P export metering         --run 1
# repeat with --run 2
```

Exit code `3` means the export was written but is not complete yet, because ACCOUNT_USAGE has
latency. Retry later. The completeness checks are:

- `query-history`: all 4 burst query IDs are present.
- `warehouse-events`: a `SUSPEND*` event appears after the last burst.
- `metering`: a row exists for every hour in the window.

Documented latency limits are up to 45 min for `QUERY_HISTORY` and up to 3 h for
`WAREHOUSE_EVENTS_HISTORY` and `WAREHOUSE_METERING_HISTORY`. The metering view's
`CREDITS_USED_CLOUD_SERVICES` column can take up to 6 h. Re-export metering after 6 h for final
numbers.

## Local checks

```bash
.venv/bin/python -m pytest -q tests/unit/test_warehouse_pilot.py
```

These tests run offline. They cover the workload and DDL contents, tags, hour-window logic, the
Run 2 ordering guard, export SQL and completeness checks, the refusal to export on the pilot
warehouse, and a simulated end-to-end run (fake cursor and clock). The simulated run verifies the
210 s gaps, the auto-suspend tail and the manifest fields.

## Caveats

- Burst start and end times in the manifest are client UTC. Use the `query-history` export for
  server-side timings.
- `observed_suspended_utc` is the first 10 s poll that saw `SUSPENDED`. Auto-suspend is applied
  periodically, so the server-side suspend in `warehouse-events` is authoritative.
- Billing has a 60 s minimum per resume. The bursts are 210 s apart, which is longer than Run 1's
  120 s auto-suspend, so the runs are expected to differ in resume count: Run 1 likely resumes
  4 times, while Run 2 likely stays up for one continuous span.

## Replicated collection

Run from the repository root in WSL. The existing pilot commands still use
`manifests/` and `exports/`. Collection data goes under `collection_data/`,
which is ignored by Git. Do not run the original pilot or use the dedicated
warehouse from another session during the collection.

```bash
export SCAR_PILOT_NO_BROWSER=1
runner=experiments/warehouse_telemetry_pilot/collection.py

# Offline schedule and SQL preview
.venv/bin/python "$runner" plan
.venv/bin/python "$runner" run --run 1

# First live collection run
.venv/bin/python -u "$runner" run --run 1 --execute

# After the telemetry is visible
for kind in query-history warehouse-events metering; do
  .venv/bin/python -u "$runner" export "$kind" --run 1 || break
done
.venv/bin/python "$runner" validate

# Continue after Run 1 validates. The preview has no Snowflake calls.
.venv/bin/python "$runner" resume
.venv/bin/python -u "$runner" resume --execute
```

The schedule seed and workload hash are recorded on first execution. There are
three blocks with all six combinations in each block. The runner waits until
one minute past the next UTC hour for each run. It opens a new Snowflake
connection per run or export. Complete browser login if prompted. An
unattended run is only practical if your connection can authenticate without
interaction. Keep WSL running and plan for approximately 18 hourly windows
plus gaps or retries.

Resume skips completed manifests and stops on an incomplete attempt. After
checking the error, confirm that no other workload is using the warehouse,
then retry the same schedule ID with `run --run N --retry --execute`.
The prior manifest is archived and the next attempt uses a fresh hour.
A completed run spanning more than one hour is retained for review and fails
validation. Export retries do not rerun the workload. Run the above export
loop with the appropriate run number for each completed run. The validator
prints one status per run and returns 3 while any run still needs attention.

## Snowflake connection configuration

Set these variables before running any command that connects to Snowflake:

```bash
export SCAR_SNOWFLAKE_CONNECTION='your_snowflake_profile'
export SCAR_EXPECTED_ACCOUNT='your_snowflake_account_locator'
export SCAR_PILOT_NO_BROWSER=1
```

Use the name of your configured Snowflake connection profile and the account
locator returned by `CURRENT_ACCOUNT()`. If prompted, open the sign-in URL
printed by the runner.
