import numpy as np
import pandas as pd
import pytest

from scar.detectors.core import REGISTRY, Detector, make_detector
from scar.features.build import LeakageError, build_features

NAMES = ["static_threshold", "rolling_mad", "seasonal", "isolation_forest", "cahd"]


@pytest.fixture(scope="module")
def feats(small_ds):
    return build_features(small_ds.metering, small_ds.warehouses, small_ds.calendar, small_ds.meta["split_bounds"])


def test_registry():
    assert set(NAMES) <= set(REGISTRY)
    with pytest.raises(KeyError):
        make_detector("nope")


@pytest.mark.parametrize("name", NAMES)
def test_interface_and_shapes(name, feats):
    d = make_detector(name).fit(feats[feats.split == "TRAIN"])
    s = d.score(feats)
    assert list(s.columns) == ["score", "expected_credits"]
    assert s.index.equals(feats.index)
    # missing metering -> no score (never an alarm on unknown cost)
    assert s.loc[feats.metering_missing, "score"].isna().all()


@pytest.mark.parametrize("name", NAMES)
def test_deterministic(name, feats):
    a = make_detector(name).fit(feats[feats.split == "TRAIN"]).score(feats)
    b = make_detector(name).fit(feats[feats.split == "TRAIN"]).score(feats)
    pd.testing.assert_frame_equal(a, b)


@pytest.mark.parametrize("name", NAMES)
def test_rejects_label_columns(name, feats):
    with pytest.raises(LeakageError):
        make_detector(name).fit(feats.assign(label="x"))


@pytest.mark.parametrize("name", NAMES)
def test_spike_scores_higher(name, feats):
    d = make_detector(name).fit(feats[feats.split == "TRAIN"])
    f2 = feats.copy()
    i = f2.index[(f2.split == "TEST") & f2.credits.notna()][100]
    base = d.score(f2).score[i]
    f2.loc[i, "credits"] = f2.loc[i, "credits"] * 20 + 5
    assert d.score(f2).score[i] > base


def test_cahd_context_discount_only_on_declared_events(feats):
    d = make_detector("cahd").fit(feats[feats.split == "TRAIN"])
    c = d.components(feats)
    assert (c["adj"][~feats.declared_event] == 0).all()
    assert (c["adj"] >= 0).all()


def test_cahd_materiality_gate(feats):
    d = make_detector("cahd", use_ewma=False).fit(feats[feats.split == "TRAIN"])
    c = d.components(feats)
    small = (feats.credits - c["expected"]) < 0.1
    assert (c["cost"][small & feats.credits.notna()] == 0).all()


def test_custom_detector_plugs_in(feats):
    class Const(Detector):
        name = "const_test"

        def fit(self, train):
            return self

        def score(self, frame):
            return pd.DataFrame({"score": np.zeros(len(frame)), "expected_credits": 0.0}, index=frame.index)
    REGISTRY["const_test"] = Const
    try:
        assert (make_detector("const_test").fit(feats).score(feats).score == 0).all()
    finally:
        REGISTRY.pop("const_test")
