"""Optional live Snowflake tests (SCAR_SNOWFLAKE_TESTS=1) and offline failure-mode tests."""
import pandas as pd
import pytest

from scar.ingestion import snowflake_telemetry as st


def test_connection_failure_is_normalised(monkeypatch):
    for k in ["SNOWFLAKE_TOKEN_FILE_PATH", "SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER"]:
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(st.SnowflakeUnavailable):
        st.get_connection()


def test_connection_bad_account_normalised():
    with pytest.raises(st.SnowflakeUnavailable):
        st.get_connection(account="invalid-account-xyz", user="u", password="p", login_timeout=5,
                          host="invalid-account-xyz.invalid")


def test_map_account_usage_handles_invalid_timestamps_and_gaps():
    df = pd.DataFrame({
        "WAREHOUSE_NAME": ["A", "A", "A", "B"],
        "START_TIME": ["2026-01-01 00:00:00", "not-a-time", "2026-01-01 03:00:00", "2026-01-01 01:00:00"],
        "CREDITS_USED": [1.0, 2.0, 0.5, 0.2], "CREDITS_USED_COMPUTE": [0.9, 1.9, 0.4, 0.2],
        "N_QUERIES": [3, 1, None, 2], "N_FAILED": [0, 0, None, 1], "EXEC_MEAN_S": [1, 1, None, 2],
        "EXEC_MAX_S": [2, 1, None, 3], "GB_SCANNED": [0.1, 0, None, 0], "QUEUED_S": [0, 0, None, 0],
        "CLUSTERS_USED": [1, 1, None, 1], "WAREHOUSE_SIZE": ["X-Small", "X-Small", None, "Small"]})
    out = st.map_account_usage(df)
    assert out.attrs["invalid_timestamps_dropped"] == 1
    assert len(out) == 2 * 4                       # complete grid: 2 warehouses x 4 hours
    assert not out.duplicated(["warehouse_id", "hour"]).any()
    assert out.loc[(out.warehouse_id == "A") & (out.hour == 1), "credits"].iloc[0] == 0.0
    assert (out.size_credits_per_hour > 0).all()


def test_run_tag_literal_is_validated():
    assert st._lit("PRI-S42") == "'PRI-S42'"
    with pytest.raises(ValueError):
        st._lit("x'; DROP DATABASE y; --")


@pytest.mark.snowflake
def test_live_telemetry_probe(tmp_path):
    rep = st.collect_telemetry(days=2, out_dir=tmp_path)
    assert set(rep["views"]) == set(st.TELEMETRY_VIEWS)
    assert all(e.get("query_id") for e in rep["query_log"] if e["status"] == "OK")
