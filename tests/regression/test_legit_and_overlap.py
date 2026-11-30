import numpy as np

from scar.detectors.core import make_detector


def test_cahd_context_reduces_flags_on_declared_events(small_run):
    f = small_run["features"]
    tr = f[f.split == "TRAIN"]
    on = make_detector("cahd").fit(tr).score(f).score
    off = make_detector("cahd", use_context=False).fit(tr).score(f).score
    ev = f.declared_event & f.credits.notna()
    assert ev.any()
    assert (on[ev] <= off[ev] + 1e-9).all()
    assert np.nanmean(on[ev]) < np.nanmean(off[ev])


def test_remediation_blocked_during_declared_events(small_run):
    for a in small_run["artifacts"].values():
        r = a["recs"]
        if len(r):
            ex = {e["anomaly_id"]: e for e in a["explanations"]}
            for row in r.itertuples():
                if ex[row.anomaly_id]["supporting_evidence"]["declared_event_hours"] > 0 and \
                        row.status not in ("NEEDS_REVIEW", "BLOCKED_DEPENDENCY"):
                    from scar.remediation.engine import POLICY_BY_CAUSE
                    if POLICY_BY_CAUSE[row.cause].block_on_declared_event:
                        assert row.status == "BLOCKED_CONTEXT"
