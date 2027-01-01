"""GET /api/summary and GET /api/health."""
from __future__ import annotations

from collections import Counter

from fastapi import APIRouter
from sqlalchemy import func, select

from api import money
from api.deps import iso, rt, v
from api.schemas import HealthOut, SummaryOut
from db.models import CostHistory, Metric, Prediction, Recommendation, RecommendationStatus, ActionType, Resource
from engine import cost, service

router = APIRouter(tags=["summary"])


def live_predictions(s, run_date):
    """Predictions of ``run_date`` for resources that still exist and still bill
    (running instances, unattached volumes, unassociated EIPs)."""
    if run_date is None:
        return []
    out = []
    for p, r in s.execute(select(Prediction, Resource).join(Resource, Resource.id == Prediction.resource_id)
                          .where(Prediction.run_date == run_date)):
        if r.state in cost.GONE or (v(r.type) == "ec2" and r.state != "running"):
            continue
        out.append(p)
    return out


@router.get("/summary", response_model=SummaryOut)
def summary():
    """Monthly cost, detected waste, potential and realised savings, state counts and
    last run times, all as of the platform clock (simulated clock in simulated mode).

    Money is in the display currency named by ``currency`` (``symbol``, ``usd_to_inr``): the stored
    USD amounts are converted once in ``api/money.py`` (decision F24), INR by default.

    * ``monthly_cost`` / ``waste_cost``: sums of ``engine.cost.resource_costs`` (monthly-equivalent)
    * ``potential_saving``: open, actionable (non-monitor) recommendations; like
      ``executed_monthly_saving`` (``done`` ones) it is the sum of the recommendation savings as
      each is shown (converted, rounded to the paisa), so it equals the sum of the listed rows
    * ``realised_saving``: money saved so far by ``done`` recommendations, pro-rated to now
    * ``cost_history``: one row per analysed day from ``cost_history``, same currency
    * ``state_counts`` / ``predicted_state_counts``: latest run's current / predicted state of
      every resource that still bills
    """
    runtime = rt()
    now = runtime.now()
    with service.session(runtime) as s:
        rows = cost.resource_costs(s, now.date(), runtime.cfg)
        latest = s.scalar(select(func.max(Prediction.run_date)))
        preds = live_predictions(s, latest)
        recs = s.scalars(select(Recommendation)).all()
        history = s.scalars(select(CostHistory).order_by(CostHistory.day)).all()
        last_metric = s.scalar(select(func.max(Metric.timestamp)))
        last_pred = s.scalar(select(func.max(Prediction.created_at)))
        res_counts = Counter(f"{v(r.type)}" for r in s.scalars(select(Resource))
                             if r.state not in cost.GONE)
        open_recs = [r for r in recs if r.status == RecommendationStatus.OPEN]
        out = {
            "as_of": now.date().isoformat(), "clock": now.isoformat(), "simulated": runtime.simulated,
            "monthly_cost": sum(x["monthly_cost"] for x in rows),
            "waste_cost": sum(x["waste_cost"] for x in rows),
            "potential_saving": cost.potential_saving(s),
            "realised_saving": cost.realised_saving(s, now, runtime.cfg),
            "executed_monthly_saving": sum(r.est_monthly_saving or 0.0 for r in recs
                                           if r.status == RecommendationStatus.DONE),
            "resource_counts": dict(res_counts),
            "state_counts": dict(Counter(v(p.current_state) or "unknown" for p in preds)),
            "predicted_state_counts": dict(Counter(v(p.predicted_state) for p in preds)),
            "open_recommendations": len(open_recs),
            "actionable_recommendations": sum(1 for r in open_recs if r.action != ActionType.MONITOR),
            "latest_run_date": iso(latest),
            "last_runs": {"collect": runtime.last_runs.get("collect"),
                          "analyse": runtime.last_runs.get("analyse"),
                          "latest_metric": iso(last_metric), "latest_prediction_created": iso(last_pred)},
            "cost_history": [{"day": c.day.isoformat(), "total_cost": c.total_cost, "waste_cost": c.waste_cost,
                              "potential_saving": c.potential_saving, "realised_saving": c.realised_saving}
                             for c in history],
        }                                                   # USD so far; converted once below
        lines = {"potential_saving": [r.est_monthly_saving for r in open_recs if r.action != ActionType.MONITOR],
                 "executed_monthly_saving": [r.est_monthly_saving for r in recs
                                             if r.status == RecommendationStatus.DONE]}
    return money.summary(money.current(), out, lines)


@router.get("/health", response_model=HealthOut)
def health():
    from api.main import DASHBOARD_DIST
    runtime = rt()
    with service.session(runtime) as s:
        s.execute(select(1))
    return {"status": "ok", "clock": runtime.now().isoformat(), "simulated": runtime.simulated,
            "adapter": runtime.cfg.aws.adapter, "db_backend": runtime.engine.url.get_backend_name(),
            "dashboard_built": (DASHBOARD_DIST / "index.html").exists()}
