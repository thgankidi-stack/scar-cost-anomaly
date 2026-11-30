import numpy as np
import pandas as pd

from scar.config import DataConfig
from scar.synthetic.generator import (ANOMALY_CAUSES, INDUSTRIES, _covered_per_hour, frame_hash, generate)


def test_deterministic(small_cfg, small_ds):
    again = generate(small_cfg.data)
    assert again.hashes() == small_ds.hashes()


def test_seed_changes_output(small_cfg, small_ds):
    other = generate(DataConfig(**{**small_cfg.data.__dict__, "seed": 8}))
    assert other.hashes()["queries"] != small_ds.hashes()["queries"]


def test_alternative_generator_differs(small_cfg, small_ds):
    alt = generate(DataConfig(**{**small_cfg.data.__dict__, "generator": "alternative"}))
    assert alt.hashes()["metering"] != small_ds.hashes()["metering"]


def test_grid_complete_and_unique(small_ds, small_cfg):
    m = small_ds.metering
    assert len(m) == small_cfg.data.warehouses * small_cfg.data.days * 24
    assert not m.duplicated(["warehouse_id", "hour"]).any()


def test_episodes_do_not_overlap_per_warehouse(small_ds):
    for _, g in small_ds.episodes.sort_values("start_hour").groupby("warehouse_id"):
        assert (g.start_hour.values[1:] >= g.end_hour.values[:-1]).all()


def test_episodes_do_not_overlap_declared_events(small_ds):
    lab = small_ds.labels
    assert not ((lab.label == "LEGITIMATE_EVENT") & lab.is_anomaly).any()


def test_labels_consistent(small_ds):
    lab = small_ds.labels
    assert set(lab[lab.is_anomaly].label) <= set(ANOMALY_CAUSES)
    assert (lab.loc[~lab.is_anomaly, "excess_credits"] == 0).all()
    assert lab[lab.is_anomaly].episode_id.notna().all()


def test_positive_excess_per_episode(small_ds):
    assert (small_ds.episodes.excess_credits > 0).mean() > 0.9


def test_missing_telemetry_flagged(small_ds):
    m = small_ds.metering
    assert m.metering_missing.any()
    assert m.loc[m.metering_missing, "credits"].isna().all()
    assert m.loc[~m.metering_missing, "credits"].notna().all()


def test_full_scale_volume():
    ds = generate(DataConfig(seed=42))
    assert len(ds.queries) >= 100_000
    assert ds.warehouses.industry.nunique() == len(INDUSTRIES)
    assert ds.metering.warehouse_id.nunique() == 20
    assert ds.metering.hour.max() + 1 == 90 * 24
    assert ds.queries.query_id.str.startswith("SYN-").all()


def test_covered_per_hour_union():
    s = np.array([0.0, 100.0, 3500.0])
    e = np.array([200.0, 300.0, 3700.0])
    c = _covered_per_hour(s, e, 2)
    assert np.allclose(c, [300.0 + 100.0, 100.0])


def test_frame_hash_order_sensitive():
    a = pd.DataFrame({"x": [1, 2]})
    assert frame_hash(a) != frame_hash(a.iloc[::-1])
