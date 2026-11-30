"""Exact dataset-hash reproducibility against committed reference hashes.

Hashes are byte-level and depend on numpy/pandas versions (e.g. pandas 3 string dtypes). The exact
check therefore runs only when numpy and pandas major.minor versions match the reference environment
(requirements-lock.txt); otherwise it is skipped with the reason stated. Within-environment determinism
is always tested in tests/unit/test_generator.py::test_deterministic.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scar.config import DataConfig
from scar.synthetic.generator import generate

ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / "results" / "reference_hashes.json"


def _mm(v):
    return tuple(v.split(".")[:2])


def _env_matches(ref):
    env = ref["environment"]
    return _mm(np.__version__) == _mm(env["numpy"]) and _mm(pd.__version__) == _mm(env["pandas"])


@pytest.mark.parametrize("gen", ["primary", "alternative"])
def test_dataset_hashes_match_reference(gen):
    ref = json.loads(REF.read_text())
    if not _env_matches(ref):
        pytest.skip(f"numpy {np.__version__}/pandas {pd.__version__} differ from reference "
                    f"{ref['environment']['numpy']}/{ref['environment']['pandas']}; byte hashes not comparable")
    assert generate(DataConfig(seed=42, generator=gen)).hashes() == ref["hashes"][f"{gen}_seed42"]
