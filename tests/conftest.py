import os

import pytest

from scar.config import DataConfig, ScarConfig
from scar.synthetic.generator import generate


@pytest.fixture(scope="session")
def small_cfg():
    return ScarConfig(data=DataConfig(days=35, warehouses=8, seed=7, episodes_per_warehouse=3.0)).validate()


@pytest.fixture(scope="session")
def small_ds(small_cfg):
    return generate(small_cfg.data)


@pytest.fixture(scope="session")
def small_run(small_cfg, small_ds):
    from scar.evaluation.pipeline import run_pipeline
    return run_pipeline(small_cfg, dataset=small_ds, persist=False, with_shap=False)


def pytest_collection_modifyitems(config, items):
    if os.environ.get("SCAR_SNOWFLAKE_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="Snowflake tests disabled (set SCAR_SNOWFLAKE_TESTS=1)")
    for it in items:
        if "snowflake" in it.keywords:
            it.add_marker(skip)
