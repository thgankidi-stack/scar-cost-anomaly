"""Anomaly detectors behind a common interface.

Every detector implements ``fit(train)`` on the TRAIN split only and
``score(frame)`` returning a DataFrame with columns ``score`` (higher = more
anomalous, NaN where metering is missing) and ``expected_credits``. Thresholds
are *not* chosen inside detectors; they are calibrated identically for all
methods on the VALIDATION split by :mod:`scar.evaluation.pipeline`.

Formal definitions are in docs/ARCHITECTURE.md (Section "Detectors").
"""
from __future__ import annotations

import warnings
from abc import ABC, abstractmethod

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from ..features.build import DRIVERS, assert_no_leakage, driver_signals

MAD_K = 1.4826
REGISTRY: dict[str, type["Detector"]] = {}


def register(cls):
    REGISTRY[cls.name] = cls
    return cls


def make_detector(name: str, **params) -> "Detector":
    if name not in REGISTRY:
        raise KeyError(f"unknown detector {name!r}; registered: {sorted(REGISTRY)}")
    return REGISTRY[name](**params)


class Detector(ABC):
    name = "base"
    #: whether :meth:`driver_contributions` is meaningful for this detector
    native_attribution = False

    @abstractmethod
    def fit(self, train: pd.DataFrame) -> "Detector": ...

    @abstractmethod
    def score(self, frame: pd.DataFrame) -> pd.DataFrame: ...

    def _check(self, frame):
        assert_no_leakage(frame)
        if not frame.index.is_unique:
            raise ValueError("frame index must be unique")


# ---------------------------------------------------------------------------
# shared robust seasonal profile (used by seasonal baseline, CAHD and IF)
# ---------------------------------------------------------------------------
class SeasonalProfile:
    """Per-warehouse robust profile of log-scaled drivers by (hour of day, weekend).

    For driver d on warehouse w, x' = log1p(x / s_wd) where s_wd is the median of
    the non-zero TRAIN values. The profile stores the TRAIN median m_{w,h,e} and a
    robust scale sigma_wd = 1.4826 * MAD of the TRAIN residuals (floored).
    """

    FLOOR = 0.15

    def fit(self, train: pd.DataFrame, drivers=DRIVERS):
        self.drivers = list(drivers)
        raw = driver_signals(train)[self.drivers]
        tr = train.assign(_we=train.is_weekend.astype(int))
        self.scale = {}
        for d in self.drivers:
            v = raw[d].where(raw[d] > 0)
            s = v.groupby(train.warehouse_id).median()
            self.scale[d] = s.fillna(float(v.median()) if v.notna().any() else 1.0).clip(lower=1e-9)
        lx = self._log(raw, train)
        lx[["warehouse_id", "hour_of_day", "_we"]] = tr[["warehouse_id", "hour_of_day", "_we"]]
        self.median = lx.groupby(["warehouse_id", "hour_of_day", "_we"])[self.drivers].median()
        self.wh_median = lx.groupby("warehouse_id")[self.drivers].median()
        res = self._log(raw, train) - self._expected_log(train)
        sig = res.abs().groupby(train.warehouse_id).median() * MAD_K
        self.sigma = sig.clip(lower=self.FLOOR).fillna(1.0)
        return self

    def _log(self, raw, frame):
        out = pd.DataFrame(index=raw.index)
        for d in self.drivers:
            s = frame.warehouse_id.map(self.scale[d]).fillna(1.0).values
            out[d] = np.log1p(raw[d].clip(lower=0).values / s)
        return out

    def _expected_log(self, frame):
        key = pd.MultiIndex.from_arrays([frame.warehouse_id, frame.hour_of_day, frame.is_weekend.astype(int)])
        e = self.median.reindex(key)
        e.index = frame.index
        fb = self.wh_median.reindex(frame.warehouse_id)
        fb.index = frame.index
        return e.fillna(fb).fillna(0.0)

    def z(self, frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Return (robust z per driver, expected raw value per driver)."""
        raw = driver_signals(frame)[self.drivers]
        lx = self._log(raw, frame)
        el = self._expected_log(frame)
        sig = self.sigma.reindex(frame.warehouse_id).fillna(1.0)
        sig.index = frame.index
        z = (lx - el) / sig
        exp = pd.DataFrame(index=frame.index)
        for d in self.drivers:
            s = frame.warehouse_id.map(self.scale[d]).fillna(1.0).values
            exp[d] = np.expm1(el[d].values) * s
        return z, exp


# ---------------------------------------------------------------------------
# 1. static threshold
# ---------------------------------------------------------------------------
@register
class StaticThreshold(Detector):
    """score = credits / P95_w(TRAIN credits). Typical budget-alert style rule."""

    name = "static_threshold"

    def __init__(self, quantile: float = 0.95):
        self.quantile = quantile

    def fit(self, train):
        self._check(train)
        self.p = train.groupby("warehouse_id").credits.quantile(self.quantile).clip(lower=1e-3)
        self.med = train.groupby("warehouse_id").credits.median()
        return self

    def score(self, frame):
        self._check(frame)
        p = frame.warehouse_id.map(self.p).fillna(float(self.p.median()))
        return pd.DataFrame({"score": frame.credits / p,
                             "expected_credits": frame.warehouse_id.map(self.med).values}, index=frame.index)


# ---------------------------------------------------------------------------
# 2. rolling median / MAD
# ---------------------------------------------------------------------------
@register
class RollingMAD(Detector):
    """score_t = (x_t - med_{t-W..t-1}) / (1.4826 MAD + eps), causal window W (hours)."""

    name = "rolling_mad"

    def __init__(self, window: int = 168, min_periods: int = 24):
        self.window, self.min_periods = window, min_periods

    def fit(self, train):
        self._check(train)
        return self

    def score(self, frame):
        self._check(frame)
        s = pd.Series(np.nan, index=frame.index)
        e = pd.Series(np.nan, index=frame.index)
        for _, g in frame.groupby("warehouse_id", sort=False):
            x = g.credits
            sh = x.shift(1)
            med = sh.rolling(self.window, min_periods=self.min_periods).median()
            mad = (sh - med).abs().rolling(self.window, min_periods=self.min_periods).median()
            eps = 0.05 * med.abs() + 0.01
            s[g.index] = (x - med) / (MAD_K * mad + eps)
            e[g.index] = med
        return pd.DataFrame({"score": s, "expected_credits": e})


# ---------------------------------------------------------------------------
# 3. seasonal statistical detector
# ---------------------------------------------------------------------------
@register
class Seasonal(Detector):
    """Robust z of log-scaled credits against the (warehouse, hour-of-day, weekend) TRAIN profile."""

    name = "seasonal"

    def fit(self, train):
        self._check(train)
        self.profile = SeasonalProfile().fit(train, drivers=["credits"])
        return self

    def score(self, frame):
        self._check(frame)
        z, exp = self.profile.z(frame)
        return pd.DataFrame({"score": z["credits"], "expected_credits": exp["credits"]})


# ---------------------------------------------------------------------------
# 4. Isolation Forest
# ---------------------------------------------------------------------------
@register
class IsolationForestDetector(Detector):
    """Isolation Forest on per-warehouse robust z of all drivers plus time encodings.

    Fitted on TRAIN rows with complete metering. ``expected_credits`` comes from the
    shared seasonal profile (Isolation Forest has no native expectation).
    """

    name = "isolation_forest"
    native_attribution = True

    def __init__(self, n_estimators: int = 200, max_samples: int = 512, random_state: int = 0,
                 contamination="auto"):
        self.params = dict(n_estimators=n_estimators, max_samples=max_samples, random_state=random_state,
                           contamination=contamination)

    def _x(self, frame):
        z, exp = self.profile.z(frame)
        x = z.copy()
        x["hod_sin"] = np.sin(2 * np.pi * frame.hour_of_day / 24)
        x["hod_cos"] = np.cos(2 * np.pi * frame.hour_of_day / 24)
        x["weekend"] = frame.is_weekend.astype(float)
        x["declared_event"] = frame.declared_event.astype(float)
        return x, exp

    def fit(self, train):
        self._check(train)
        self.profile = SeasonalProfile().fit(train)
        x, _ = self._x(train)
        ok = x.notna().all(axis=1)
        self.feature_names = list(x.columns)
        self.model = IsolationForest(**self.params).fit(x[ok].values)
        return self

    def score(self, frame):
        self._check(frame)
        x, exp = self._x(frame)
        ok = x.notna().all(axis=1)
        s = pd.Series(np.nan, index=frame.index)
        if ok.any():
            s[ok] = -self.model.score_samples(x[ok].values)
        return pd.DataFrame({"score": s, "expected_credits": exp["credits"]})

    def design_matrix(self, frame):
        return self._x(frame)[0]


# ---------------------------------------------------------------------------
# 5. Context-Aware Hybrid Detector (CAHD)
# ---------------------------------------------------------------------------
VOLUME_DRIVERS = ["nq", "queue", "clusters"]
STRUCTURAL_DRIVERS = ["rate", "idle", "fail", "exec_mean", "exec_max", "gb_per_query", "tok"]


@register
class CAHD(Detector):
    """Context-Aware Hybrid Detector.

    1. Seasonal robust z-scores z_d for every driver d (shared profile).
    2. Context adjustment: during *declared* business events the expected log
       credits are shifted by beta_w * max(z_nq, 0) (z units), where beta_w is
       the TRAIN OLS slope of z_credits on z_nq, clipped to [0, 1.5]. Outside declared events no adjustment is made, so
       undeclared volume growth remains detectable.
    3. Cost gate: c_t = max(z_credits_adj, 0) * 1[x_t - E_t >= delta], delta = 0.1
       credits/h chosen a priori (materiality). Hours without a material positive
       cost deviation cannot alarm on their own.
    4. Structural evidence: s_t = max_{d in structural} max(z_d, 0).
    5. score_t = max(c_t + lambda * min(s_t, s_cap) * 1[c_t > 0],  EWMA_alpha(c)_t).
       The EWMA term (causal) lets slow drifts (oversizing, growth) accumulate.
    """

    name = "cahd"
    native_attribution = True

    def __init__(self, lam: float = 0.25, s_cap: float = 8.0, ewma_alpha: float = 0.15,
                 min_excess_credits: float = 0.1, use_context: bool = True, use_gate: bool = True,
                 use_structural: bool = True, use_ewma: bool = True, use_materiality: bool = True):
        self.lam, self.s_cap, self.alpha = lam, s_cap, ewma_alpha
        self.min_excess = min_excess_credits
        self.use_materiality = use_materiality
        self.use_context, self.use_gate = use_context, use_gate
        self.use_structural, self.use_ewma = use_structural, use_ewma

    def fit(self, train):
        self._check(train)
        self.profile = SeasonalProfile().fit(train)
        z, _ = self.profile.z(train)
        beta = {}
        for w, g in z.groupby(train.warehouse_id):
            a, b = g["nq"], g["credits"]
            ok = a.notna() & b.notna()
            a, b = a[ok], b[ok]
            if len(a) < 48 or a.var() < 1e-9:
                beta[w] = 0.5
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                beta[w] = float(np.clip(np.cov(a, b)[0, 1] / a.var(), 0.0, 1.5))
        self.beta = pd.Series(beta)
        return self

    def components(self, frame):
        z, exp = self.profile.z(frame)
        zc = z["credits"].copy()
        adj = pd.Series(0.0, index=frame.index)
        if self.use_context:
            beta = frame.warehouse_id.map(self.beta).fillna(0.5)
            adj = (beta * z["nq"].clip(lower=0)).where(frame.declared_event, 0.0).fillna(0.0)
            zc = zc - adj
        sig_c = self.profile.sigma["credits"].reindex(frame.warehouse_id).values
        expected = exp["credits"] * np.exp(adj.values * sig_c)
        c = zc.clip(lower=0) if self.use_gate else zc
        if self.use_materiality:
            material = (frame.credits - expected) >= self.min_excess
            c = c.where(material | frame.credits.isna(), 0.0)
        s = z[STRUCTURAL_DRIVERS].clip(lower=0).max(axis=1).clip(upper=self.s_cap)
        inst = c + (self.lam * s * (c > 0) if self.use_structural else 0.0)
        if self.use_ewma:
            ew = c.fillna(0).groupby(frame.warehouse_id).transform(
                lambda v: v.ewm(alpha=self.alpha, adjust=False).mean())
            score = np.maximum(inst, ew).where(inst.notna())
        else:
            score = inst
        return dict(z=z, adj=adj, cost=c, structural=s, score=score, expected=expected, expected_drivers=exp)

    def score(self, frame):
        self._check(frame)
        c = self.components(frame)
        return pd.DataFrame({"score": c["score"], "expected_credits": c["expected"]})
