import numpy as np
import pandas as pd
import pytest

from scar.features.build import LeakageError, assert_no_leakage, build_features


def _feats(ds):
    return build_features(ds.metering, ds.warehouses, ds.calendar, ds.meta["split_bounds"])


def test_no_label_columns(small_ds):
    f = _feats(small_ds)
    assert_no_leakage(f)
    assert not {"is_anomaly", "label", "episode_id", "excess_credits"} & set(f.columns)


def test_leakage_guard_rejects_labels(small_ds):
    bad = small_ds.metering.assign(is_anomaly=False)
    with pytest.raises(LeakageError):
        build_features(bad, small_ds.warehouses, small_ds.calendar, small_ds.meta["split_bounds"])


def test_chronological_splits(small_ds):
    f = _feats(small_ds)
    mx = f.groupby("split").hour.max()
    mn = f.groupby("split").hour.min()
    assert mx["TRAIN"] < mn["VALIDATION"] and mx["VALIDATION"] < mn["TEST"]


def test_duplicates_removed(small_ds):
    dup = pd.concat([small_ds.metering, small_ds.metering.iloc[:50]])
    f = build_features(dup, small_ds.warehouses, small_ds.calendar, small_ds.meta["split_bounds"])
    assert not f.duplicated(["warehouse_id", "hour"]).any()
    assert len(f) == len(small_ds.metering)


def test_missing_values_marked(small_ds):
    m = small_ds.metering.copy()
    m.loc[m.index[:10], "credits"] = np.nan
    m.loc[m.index[:10], "metering_missing"] = False
    f = build_features(m, small_ds.warehouses, small_ds.calendar, small_ds.meta["split_bounds"])
    assert f.loc[f.credits.isna(), "metering_missing"].all()


def test_declared_events_marked(small_ds):
    f = _feats(small_ds)
    assert f.declared_event.any()
