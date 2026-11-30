"""Policy-governed remediation recommendations (DRY_RUN only).

SCAR v0.1 never executes remediation. :func:`execute` always raises
:class:`UnauthorizedRemediationError`; SQL text is rendered for human review
only. The engine sees explanations and observable context, never ground truth.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

MODE = "DRY_RUN"


class UnauthorizedRemediationError(PermissionError):
    pass


@dataclass(frozen=True)
class Policy:
    policy_id: str
    cause: str
    action: str
    category: str          # right-sizing | auto-suspend | query-optimisation | retry | scheduling | concurrency | governance
    risk: str              # LOW | MEDIUM | HIGH
    requires_approval: bool
    block_on_declared_event: bool
    min_evidence_share: float
    sql_template: str
    rollback_template: str


POLICIES = [
    Policy("POL_RIGHT_SIZE", "WAREHOUSE_OVERSIZING", "RIGHT_SIZE_WAREHOUSE", "right-sizing", "MEDIUM", True, True,
           0.35, "ALTER WAREHOUSE {wh} SET WAREHOUSE_SIZE = '{target_size}'",
           "ALTER WAREHOUSE {wh} SET WAREHOUSE_SIZE = '{current_size}'"),
    Policy("POL_AUTO_SUSPEND", "IDLE_CONSUMPTION", "TUNE_AUTO_SUSPEND", "auto-suspend", "LOW", False, False, 0.35,
           "ALTER WAREHOUSE {wh} SET AUTO_SUSPEND = 60",
           "ALTER WAREHOUSE {wh} SET AUTO_SUSPEND = {current_auto_suspend}"),
    Policy("POL_QUERY_OPT", "QUERY_INEFFICIENCY", "OPTIMIZE_QUERIES", "query-optimisation", "LOW", False, False, 0.3,
           "-- ADVISORY: review pruning/clustering for evidence queries {query_ids}", "-- no state change"),
    Policy("POL_TIMEOUT", "RUNAWAY_QUERY", "SET_STATEMENT_TIMEOUT", "query-optimisation", "MEDIUM", True, True, 0.35,
           "ALTER WAREHOUSE {wh} SET STATEMENT_TIMEOUT_IN_SECONDS = 3600",
           "ALTER WAREHOUSE {wh} UNSET STATEMENT_TIMEOUT_IN_SECONDS"),
    Policy("POL_RETRY", "RETRY_STORM", "MITIGATE_RETRY_STORM", "retry", "MEDIUM", True, False, 0.35,
           "ALTER TASK {task} SET SUSPEND_TASK_AFTER_NUM_FAILURES = 3",
           "ALTER TASK {task} UNSET SUSPEND_TASK_AFTER_NUM_FAILURES"),
    Policy("POL_CONCURRENCY", "CONCURRENCY_SPIKE", "MANAGE_CONCURRENCY", "concurrency", "MEDIUM", True, True, 0.3,
           "ALTER WAREHOUSE {wh} SET MAX_CONCURRENCY_LEVEL = 8  -- and stagger dashboard refresh schedules",
           "ALTER WAREHOUSE {wh} UNSET MAX_CONCURRENCY_LEVEL"),
    Policy("POL_GROWTH", "WORKLOAD_GROWTH", "SCHEDULE_AND_BUDGET_WORKLOAD", "scheduling", "HIGH", True, True, 0.4,
           "-- ADVISORY: assign resource monitor / budget to {wh}; review new workload owners and schedules",
           "-- no state change"),
    Policy("POL_AI_BUDGET", "AI_INFERENCE_SURGE", "ENFORCE_AI_BUDGET", "governance", "MEDIUM", True, True, 0.35,
           "-- ADVISORY: set a budget / usage alert for AI functions used on {wh}", "-- no state change"),
]
POLICY_BY_CAUSE = {p.cause: p for p in POLICIES}
CORRECT_ACTION = {p.cause: p.action for p in POLICIES}
CORRECT_ACTION.update({"LEGITIMATE_EVENT": "NO_ACTION", None: "NO_ACTION"})
SIZES = ["XSMALL", "SMALL", "MEDIUM", "LARGE", "XLARGE", "XXLARGE"]


def _rid(*parts) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:20]


def recommend(explanations: list[dict], warehouses: pd.DataFrame, run_id: str,
              dependencies: dict | None = None, auto_approve_low_risk: bool = True,
              min_incident_hours: int = 2) -> tuple[pd.DataFrame, list]:
    """Create one governed recommendation per explained incident plus an audit trail.

    Status values: AUTO_APPROVED_DRY_RUN, PENDING_APPROVAL, BLOCKED_CONTEXT,
    NEEDS_REVIEW (weak/missing evidence or incident shorter than ``min_incident_hours``),
    BLOCKED_DEPENDENCY.
    """
    wh = warehouses.set_index("warehouse_id")
    deps = dependencies or {}
    recs, audit = [], []
    for e in explanations:
        top = e["root_cause_candidates"][0]
        pol = POLICY_BY_CAUSE[top["cause"]]
        w = wh.loc[e["warehouse_id"]]
        checks = {}
        checks["evidence_share_ok"] = top["evidence_share"] >= pol.min_evidence_share
        checks["evidence_complete"] = len(e["missing_evidence"]) == 0
        checks["persistent"] = (e["end_hour"] - e["start_hour"]) >= min_incident_hours
        checks["no_declared_event"] = e["supporting_evidence"]["declared_event_hours"] == 0
        downstream = deps.get(e["warehouse_id"], [])
        checks["no_downstream_dependency"] = not (pol.cause == "RETRY_STORM" and downstream)
        if pol.block_on_declared_event and not checks["no_declared_event"]:
            status = "BLOCKED_CONTEXT"
        elif not checks["no_downstream_dependency"]:
            status = "BLOCKED_DEPENDENCY"
        elif not (checks["evidence_share_ok"] and checks["evidence_complete"] and checks["persistent"]):
            status = "NEEDS_REVIEW"
        elif pol.requires_approval or (w.environment == "PROD" and pol.risk != "LOW") or not auto_approve_low_risk:
            status = "PENDING_APPROVAL"
        else:
            status = "AUTO_APPROVED_DRY_RUN"
        sizes = e["supporting_evidence"]["warehouse_sizes"]
        cur = sizes[-1] if sizes else w.base_size
        sql = pol.sql_template.format(wh=w.warehouse_name, target_size=w.base_size, current_size=cur,
                                      current_auto_suspend=int(w.auto_suspend_s), task=f"{w.warehouse_name}_TASK",
                                      query_ids=",".join(e["query_ids"][:3]))
        rb = pol.rollback_template.format(wh=w.warehouse_name, current_size=cur,
                                          current_auto_suspend=int(w.auto_suspend_s), task=f"{w.warehouse_name}_TASK")
        rec_id = _rid(run_id, e["anomaly_id"], pol.policy_id)
        recs.append(dict(recommendation_id=rec_id, run_id=run_id, anomaly_id=e["anomaly_id"],
                         warehouse_id=e["warehouse_id"], start_hour=e["start_hour"], end_hour=e["end_hour"],
                         cause=pol.cause, evidence_share=top["evidence_share"], policy_id=pol.policy_id,
                         action=pol.action, category=pol.category, risk=pol.risk, status=status, mode=MODE,
                         rendered_sql=sql, rollback_sql=rb, checks=json.dumps(checks, sort_keys=True),
                         executed=False))
        audit.append(dict(audit_id=_rid(rec_id, "CREATED"), recommendation_id=rec_id, run_id=run_id,
                          event="RECOMMENDATION_CREATED", mode=MODE, status=status, policy=asdict(pol),
                          checks=checks, executed=False,
                          note="DRY_RUN: SQL rendered for review only; nothing was executed."))
    return pd.DataFrame(recs), audit


def execute(recommendation: dict, *_, **__):
    """Refuse execution unconditionally in SCAR v0.1."""
    raise UnauthorizedRemediationError(
        f"SCAR v{__import__('scar').__version__} runs in {MODE} mode only; "
        f"recommendation {recommendation.get('recommendation_id')} was not executed.")


ACTIONABLE = {"AUTO_APPROVED_DRY_RUN", "PENDING_APPROVAL"}
APPROVAL_LATENCY_H = {"AUTO_APPROVED_DRY_RUN": 1, "PENDING_APPROVAL": 4}


def simulated_savings(recs: pd.DataFrame, incidents: pd.DataFrame, labels: pd.DataFrame,
                      episodes: pd.DataFrame, effectiveness: float = 0.8) -> dict:
    """SIMULATED credit savings with per-(warehouse, hour) de-duplication.

    A recommendation contributes only if (a) it is actionable, (b) its incident
    overlaps a ground-truth episode and (c) its action is the correct action for
    that episode's cause. It "saves" ``effectiveness`` x excess credits for the
    episode hours from (first flagged hour + approval latency) to episode end.

    Savable hours from all recommendations are collected in a set keyed by
    (warehouse_id, hour), so overlapping or fragmented incidents on the same
    episode can never count an hour twice (fixes prior defect D3). The naive
    per-recommendation sum is also returned for comparison only.
    """
    exc = labels.set_index(["warehouse_id", "hour"]).excess_credits
    ep = episodes.set_index("episode_id")
    inc = incidents.set_index("incident_id")
    ledger: set[tuple[str, int]] = set()
    naive = 0.0
    n_contrib = 0
    for r in recs.itertuples():
        if r.status not in ACTIONABLE:
            continue
        e_id = inc.loc[r.anomaly_id, "episode_id"] if r.anomaly_id in inc.index else None
        if e_id is None or pd.isna(e_id):
            continue
        e = ep.loc[e_id]
        if CORRECT_ACTION.get(e.cause) != r.action:
            continue
        a = max(int(r.start_hour) + APPROVAL_LATENCY_H[r.status], int(e.start_hour))
        hrs = [(e.warehouse_id, h) for h in range(a, int(e.end_hour))]
        if not hrs:
            continue
        n_contrib += 1
        naive += effectiveness * float(sum(max(exc.get(k, 0.0), 0.0) for k in hrs))
        ledger.update(hrs)
    dedup = effectiveness * float(sum(max(exc.get(k, 0.0), 0.0) for k in ledger))
    injected = float(episodes.excess_credits.clip(lower=0).sum())
    return dict(simulated_saved_credits=dedup, naive_sum_credits_DO_NOT_REPORT=naive,
                injected_excess_credits=injected,
                saved_pct_of_injected=(100 * dedup / injected) if injected > 0 else 0.0,
                n_contributing_recommendations=n_contrib, n_unique_hours=len(ledger),
                semantics="SIMULATED synthetic credits; not verified financial savings")


def recommendation_correctness(recs: pd.DataFrame, incidents: pd.DataFrame) -> dict:
    """Share of recommendations whose action matches the correct action for the true cause
    (NO_ACTION for incidents without an overlapping anomaly episode), and governed precision."""
    if recs.empty:
        return dict(action_accuracy=float("nan"), actionable_precision=float("nan"), n=0,
                    n_actionable_false_positive=0)
    inc = incidents.set_index("incident_id")
    truth = recs.anomaly_id.map(inc.true_cause)
    act = recs.status.isin(ACTIONABLE)
    is_fp = truth.isna().values
    right_action = recs.action.values == truth.map(lambda c: CORRECT_ACTION.get(c if isinstance(c, str) else None))
    # a false-positive incident is handled correctly only if governance withheld action
    correct = np.where(is_fp, ~act.values, right_action.values)
    acted_correct = (correct & act.values)
    fp_act = act.values & is_fp
    return dict(action_accuracy=float(correct.mean()),
                actionable_precision=float(acted_correct.sum() / act.sum()) if act.sum() else float("nan"),
                n=int(len(recs)), n_actionable=int(act.sum()), n_actionable_false_positive=int(fp_act.sum()),
                status_counts=recs.status.value_counts().to_dict())
