"""Configuration model for SCAR runs.

A run is fully described by a :class:`ScarConfig`. Configs are loaded from YAML,
validated eagerly, and hashed so that every artifact can be traced back to the
exact parameters that produced it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

DETECTORS = ["static_threshold", "rolling_mad", "seasonal", "isolation_forest", "cahd"]
GENERATORS = ["primary", "alternative"]


class ConfigError(ValueError):
    """Raised for invalid configuration values."""


@dataclass
class DataConfig:
    days: int = 90
    warehouses: int = 20
    seed: int = 42
    generator: str = "primary"
    query_rate_scale: float = 1.0
    anomaly_magnitude: float = 1.0
    episodes_per_warehouse: float = 2.5
    telemetry_gap_rate: float = 0.004
    train_frac: float = 0.6
    valid_frac: float = 0.15


@dataclass
class DetectConfig:
    detectors: list[str] = field(default_factory=lambda: list(DETECTORS))
    merge_gap_hours: int = 2
    threshold_strategy: str = "max_f1_validation"
    threshold_multiplier: float = 1.0
    cahd: dict[str, Any] = field(default_factory=dict)


@dataclass
class RemediationConfig:
    mode: str = "DRY_RUN"
    effectiveness: float = 0.8
    auto_approve_low_risk: bool = True


@dataclass
class ScarConfig:
    data: DataConfig = field(default_factory=DataConfig)
    detect: DetectConfig = field(default_factory=DetectConfig)
    remediation: RemediationConfig = field(default_factory=RemediationConfig)
    output_dir: str = "results/runs"

    def validate(self) -> "ScarConfig":
        d = self.data
        if not (14 <= d.days <= 730):
            raise ConfigError("data.days must be between 14 and 730")
        if not (1 <= d.warehouses <= 500):
            raise ConfigError("data.warehouses must be between 1 and 500")
        if d.generator not in GENERATORS:
            raise ConfigError(f"data.generator must be one of {GENERATORS}")
        if not (0 < d.train_frac < 1 and 0 < d.valid_frac < 1 and d.train_frac + d.valid_frac < 0.95):
            raise ConfigError("train_frac + valid_frac must be < 0.95 and both in (0, 1)")
        if d.anomaly_magnitude <= 0 or d.query_rate_scale <= 0:
            raise ConfigError("anomaly_magnitude and query_rate_scale must be positive")
        if not (0 <= d.telemetry_gap_rate < 0.5):
            raise ConfigError("telemetry_gap_rate must be in [0, 0.5)")
        bad = [x for x in self.detect.detectors if x not in DETECTORS]
        if bad or not self.detect.detectors:
            raise ConfigError(f"unknown detectors {bad}; valid: {DETECTORS}")
        if self.detect.merge_gap_hours < 0:
            raise ConfigError("detect.merge_gap_hours must be >= 0")
        if self.remediation.mode != "DRY_RUN":
            raise ConfigError("remediation.mode must be DRY_RUN; SCAR v0.1 never executes remediation")
        if not (0 <= self.remediation.effectiveness <= 1):
            raise ConfigError("remediation.effectiveness must be in [0, 1]")
        return self

    def to_dict(self) -> dict:
        return asdict(self)

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:16]


def _merge(dc_cls, values: dict | None):
    values = values or {}
    known = {f for f in dc_cls.__dataclass_fields__}
    unknown = set(values) - known
    if unknown:
        raise ConfigError(f"unknown keys for {dc_cls.__name__}: {sorted(unknown)}")
    return dc_cls(**values)


def from_dict(raw: dict | None) -> ScarConfig:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("config root must be a mapping")
    unknown = set(raw) - {"data", "detect", "remediation", "output_dir"}
    if unknown:
        raise ConfigError(f"unknown top-level keys: {sorted(unknown)}")
    cfg = ScarConfig(
        data=_merge(DataConfig, raw.get("data")),
        detect=_merge(DetectConfig, raw.get("detect")),
        remediation=_merge(RemediationConfig, raw.get("remediation")),
        output_dir=raw.get("output_dir", "results/runs"),
    )
    return cfg.validate()


def load_config(path: str | Path | None) -> ScarConfig:
    if path is None:
        return ScarConfig().validate()
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"config file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text())
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML in {p}: {e}") from e
    return from_dict(raw)
