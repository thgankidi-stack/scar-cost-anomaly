import json

import pandas as pd
import pytest

from scar.explainability.rca import CAUSES, rank_causes
from scar.features.build import DRIVERS
from scar.remediation import engine

REQUIRED_KEYS = {"anomaly_id", "observed_credits", "expected_credits", "anomaly_score", "root_cause_candidates",
                 "supporting_evidence", "feature_contributions", "query_ids", "missing_evidence", "limitations"}


def test_rank_causes_signature():
    z = pd.DataFrame([{d: 0.0 for d in DRIVERS}])
    z["rate"] = 6.0
    r = rank_causes(z)
    assert r[0][0] == "WAREHOUSE_OVERSIZING"
    assert abs(sum(v for _, v in r) - 1.0) < 1e-9
    assert {c for c, _ in r} == set(CAUSES)


def test_rank_causes_all_zero_deterministic():
    z = pd.DataFrame([{d: -1.0 for d in DRIVERS}])
    assert rank_causes(z) == rank_causes(z)
    assert all(v == 0 for _, v in rank_causes(z))


def test_explanations_have_required_fields(small_run):
    ex = small_run["artifacts"]["cahd"]["explanations"]
    assert ex, "expected at least one incident"
    for e in ex:
        assert REQUIRED_KEYS <= set(e)
        assert "not a probability" in e["score_semantics"]
        assert len(e["root_cause_candidates"]) == 3


def test_explanations_json_serialisable(small_run):
    json.dumps(small_run["artifacts"]["cahd"]["explanations"])


def test_missing_evidence_reported(small_run):
    from scar.explainability.rca import explain_incidents
    from scar.detectors.core import SeasonalProfile
    f = small_run["features"]
    inc = small_run["artifacts"]["cahd"]["incidents"].head(3)
    sc = small_run["artifacts"]["cahd"]["scores"]
    prof = SeasonalProfile().fit(f[f.split == "TRAIN"])
    ex = explain_incidents(inc, f, sc, prof, None, "cahd")
    assert all("query history not supplied" in e["missing_evidence"] for e in ex)


def _expl(cause="WAREHOUSE_OVERSIZING", share=0.9, event_hours=0, missing=(), wh="WH001", s=10, e=20):
    return dict(anomaly_id="INC-1", warehouse_id=wh, start_hour=s, end_hour=e, query_ids=["SYN-1"],
                root_cause_candidates=[{"cause": cause, "evidence_share": share}],
                supporting_evidence={"declared_event_hours": event_hours, "warehouse_sizes": ["LARGE"]},
                missing_evidence=list(missing))


def test_policy_statuses(small_ds):
    w = small_ds.warehouses
    wid = w.warehouse_id.iloc[0]
    r, _ = engine.recommend([_expl(wh=wid)], w, "R")
    assert r.status[0] == "PENDING_APPROVAL" and r["mode"][0] == "DRY_RUN" and not r.executed[0]
    r, _ = engine.recommend([_expl(wh=wid, event_hours=3)], w, "R")
    assert r.status[0] == "BLOCKED_CONTEXT"
    r, _ = engine.recommend([_expl(wh=wid, share=0.1)], w, "R")
    assert r.status[0] == "NEEDS_REVIEW"
    r, _ = engine.recommend([_expl(wh=wid, missing=["gap"])], w, "R")
    assert r.status[0] == "NEEDS_REVIEW"
    r, _ = engine.recommend([_expl(wh=wid, s=10, e=11)], w, "R")
    assert r.status[0] == "NEEDS_REVIEW"
    r, _ = engine.recommend([_expl(cause="RETRY_STORM", wh=wid)], w, "R", dependencies={wid: ["DOWNSTREAM"]})
    assert r.status[0] == "BLOCKED_DEPENDENCY"


def test_audit_trail_records_dry_run(small_ds):
    w = small_ds.warehouses
    r, audit = engine.recommend([_expl(wh=w.warehouse_id.iloc[0])], w, "R")
    assert audit[0]["executed"] is False and audit[0]["mode"] == "DRY_RUN"
    assert audit[0]["recommendation_id"] == r.recommendation_id[0]


def test_every_cause_has_policy():
    assert set(CAUSES) == set(engine.POLICY_BY_CAUSE)
