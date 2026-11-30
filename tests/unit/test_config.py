import pytest

from scar.config import ConfigError, from_dict, load_config


def test_defaults_validate():
    cfg = load_config(None)
    assert cfg.data.days == 90 and cfg.data.warehouses == 20
    assert cfg.remediation.mode == "DRY_RUN"


@pytest.mark.parametrize("raw", [
    {"data": {"days": 3}},
    {"data": {"warehouses": 0}},
    {"data": {"generator": "nope"}},
    {"data": {"train_frac": 0.9, "valid_frac": 0.2}},
    {"data": {"unknown_key": 1}},
    {"detect": {"detectors": ["magic"]}},
    {"detect": {"detectors": []}},
    {"remediation": {"mode": "EXECUTE"}},
    {"remediation": {"effectiveness": 1.5}},
    {"bogus": {}},
])
def test_invalid_configs_rejected(raw):
    with pytest.raises(ConfigError):
        from_dict(raw)


def test_invalid_yaml(tmp_path):
    p = tmp_path / "bad.yml"
    p.write_text("data: [unclosed")
    with pytest.raises(ConfigError):
        load_config(p)


def test_missing_file():
    with pytest.raises(ConfigError):
        load_config("does/not/exist.yml")


def test_hash_stable_and_sensitive():
    a, b = from_dict({}), from_dict({})
    assert a.hash() == b.hash()
    assert from_dict({"data": {"seed": 1}}).hash() != a.hash()
