import numpy as np
import pandas as pd

from scar.evaluation.metrics import (calibrate_threshold, group_incidents, match_incidents, mean_ci,
                                     point_metrics)


def test_point_metrics_basic():
    s = pd.Series([0.1, 0.9, 0.8, 0.2, np.nan])
    f = s >= 0.5
    y = pd.Series([0, 1, 0, 0, 1]).astype(bool)
    m = point_metrics(s, f, y)
    assert m["tp"] == 1 and m["fp"] == 1 and m["fn"] == 0 and m["n_unscored"] == 1
    assert m["precision"] == 0.5 and m["recall"] == 1.0


def test_threshold_calibration_finds_separator():
    s = pd.Series(np.r_[np.linspace(0, 1, 90), np.linspace(5, 6, 10)])
    y = pd.Series(np.r_[np.zeros(90), np.ones(10)]).astype(bool)
    t = calibrate_threshold(s, y)
    assert 1 < t <= 5


def test_group_incidents_merges_gaps():
    fr = pd.DataFrame({"warehouse_id": ["A"] * 10, "hour": range(10)})
    flags = pd.Series([1, 1, 0, 0, 1, 0, 0, 0, 0, 1], dtype=bool)
    inc = group_incidents(fr, flags, merge_gap=2)
    assert list(zip(inc.start_hour, inc.end_hour)) == [(0, 5), (9, 10)]


def test_match_incidents_largest_overlap():
    inc = pd.DataFrame({"incident_id": ["I1"], "warehouse_id": ["A"], "start_hour": [5], "end_hour": [20],
                        "n_flagged_hours": [15]})
    ep = pd.DataFrame({"episode_id": ["E1", "E2"], "warehouse_id": ["A", "A"], "cause": ["X", "Y"],
                       "start_hour": [0, 8], "end_hour": [7, 30]})
    m = match_incidents(inc, ep)
    assert m.episode_id[0] == "E2" and m.true_cause[0] == "Y"


def test_mean_ci():
    mu, lo, hi = mean_ci([0.5, 0.6, 0.7, np.nan])
    assert lo <= mu <= hi and abs(mu - 0.6) < 1e-12
