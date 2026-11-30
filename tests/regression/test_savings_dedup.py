"""Regression for prior defect D3: simulated savings double-counted fragmented or
overlapping incidents on the same anomaly episode."""
import pandas as pd
import pytest

from scar.remediation.engine import simulated_savings

EP = pd.DataFrame({"episode_id": ["E1"], "warehouse_id": ["W"], "cause": ["IDLE_CONSUMPTION"],
                   "start_hour": [10], "end_hour": [30], "excess_credits": [20.0]})
LAB = pd.DataFrame({"warehouse_id": "W", "hour": range(0, 40),
                    "excess_credits": [1.0 if 10 <= h < 30 else 0.0 for h in range(40)]})


def _inc(spans):
    return pd.DataFrame({"incident_id": [f"I{i}" for i in range(len(spans))], "warehouse_id": "W",
                         "start_hour": [a for a, _ in spans], "end_hour": [b for _, b in spans],
                         "episode_id": "E1", "true_cause": "IDLE_CONSUMPTION"})


def _recs(inc, status="AUTO_APPROVED_DRY_RUN", action="TUNE_AUTO_SUSPEND"):
    return pd.DataFrame({"anomaly_id": inc.incident_id, "status": status, "action": action,
                         "start_hour": inc.start_hour, "end_hour": inc.end_hour})


def test_single_incident_reference():
    inc = _inc([(10, 12)])
    s = simulated_savings(_recs(inc), inc, LAB, EP, effectiveness=1.0)
    assert s["simulated_saved_credits"] == pytest.approx(19.0)  # hours 11..29


def test_fragmented_incidents_not_double_counted():
    one = _inc([(10, 12)])
    many = _inc([(10, 12), (14, 15), (18, 19), (25, 27)])
    a = simulated_savings(_recs(one), one, LAB, EP, 1.0)["simulated_saved_credits"]
    b = simulated_savings(_recs(many), many, LAB, EP, 1.0)
    assert b["simulated_saved_credits"] == pytest.approx(a)
    assert b["naive_sum_credits_DO_NOT_REPORT"] > b["simulated_saved_credits"]  # the old defect


def test_overlapping_incidents_not_double_counted():
    inc = _inc([(10, 20), (12, 25), (15, 30)])
    s = simulated_savings(_recs(inc), inc, LAB, EP, 1.0)
    assert s["simulated_saved_credits"] <= EP.excess_credits.sum() + 1e-9
    assert s["n_unique_hours"] <= 20


@pytest.mark.parametrize("k", [1, 2, 5, 10, 20])
def test_never_exceeds_injected_excess(k):
    inc = _inc([(10 + i, 11 + i) for i in range(k)])
    s = simulated_savings(_recs(inc), inc, LAB, EP, 1.0)
    assert s["simulated_saved_credits"] <= s["injected_excess_credits"] + 1e-9


def test_wrong_action_or_blocked_saves_nothing():
    inc = _inc([(10, 12)])
    assert simulated_savings(_recs(inc, action="RIGHT_SIZE_WAREHOUSE"), inc, LAB, EP)["simulated_saved_credits"] == 0
    assert simulated_savings(_recs(inc, status="BLOCKED_CONTEXT"), inc, LAB, EP)["simulated_saved_credits"] == 0
    assert simulated_savings(_recs(inc, status="NEEDS_REVIEW"), inc, LAB, EP)["simulated_saved_credits"] == 0


def test_false_positive_incident_saves_nothing():
    inc = _inc([(35, 37)]).assign(episode_id=None, true_cause=None)
    assert simulated_savings(_recs(inc), inc, LAB, EP)["simulated_saved_credits"] == 0


def test_pipeline_savings_bounded(small_run):
    for name, m in small_run["metrics"].items():
        if "simulated_saved_credits" in m:
            assert m["simulated_saved_credits"] <= m["injected_excess_credits"] + 1e-9, name
            assert "SIMULATED" in m["semantics"]
