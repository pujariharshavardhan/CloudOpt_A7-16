"""Cost estimator (AC-5.4, Guide A5, §9.6).

Monthly cost per resource (``cost.hours_per_month`` = 730):

* EC2, running        ``hourly_price x 730`` (no price known -> ``vcpu x price_per_vcpu_hour``,
                      the study's price); stopped / terminated -> 0 (EBS root volumes are
                      not modelled)
* EBS volume          ``size_gb x gb_month_price`` (deleted -> 0)
* Elastic IP          ``hourly_price x 730`` (bundled public-IPv4 price; released -> 0)
* RDS                 ``hourly_price x 730`` (inventory only, never waste)

Waste fraction: EC2 by its prediction for the day -- Idle 1.0, Underutilized 0.5,
Active / collecting 0 (A5 uses the *predicted* class, as the cost study does); an
unattached volume 1.0; an unassociated EIP 1.0.

``write_cost_history(session, day)`` upserts one ``cost_history`` row per day:
``total_cost`` and ``waste_cost`` (monthly-equivalent USD), ``potential_saving`` (open,
actionable recommendations) and ``realised_saving`` = for every recommendation in status
``done``, its ``est_monthly_saving`` pro-rated by the hours from its execution time to the
end of ``day`` (``x hours / 730``), i.e. the dollars actually saved so far.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from cloudopt.config import Config, get_config
from db.models import (ActionType, CostHistory, Prediction, Recommendation, RecommendationStatus, Resource,
                       ResourceType)

WASTE_FRACTION = {"idle": 1.0, "underutilized": 0.5, "active": 0.0, "collecting": 0.0}
GONE = {"terminated", "deleted", "released"}


def _v(x) -> Optional[str]:
    return None if x is None else getattr(x, "value", x)


def monthly_cost(r: Resource, cfg: Config | None = None) -> float:
    """Monthly-equivalent USD of one resource in its current state."""
    cfg = cfg or get_config()
    h = cfg.cost.hours_per_month
    if r.state in GONE:
        return 0.0
    if r.type == ResourceType.EC2:
        if r.state != "running":
            return 0.0
        price = r.hourly_price if r.hourly_price is not None else (r.vcpu or 0) * cfg.cost.price_per_vcpu_hour
        return price * h
    if r.type == ResourceType.EBS:
        return (r.size_gb or 0.0) * (r.gb_month_price or 0.0)
    if r.type in (ResourceType.EIP, ResourceType.RDS):
        return (r.hourly_price or 0.0) * h
    return 0.0


def waste_fraction(r: Resource, prediction: Optional[Prediction]) -> float:
    if r.state in GONE:
        return 0.0
    if r.type == ResourceType.EC2:
        if r.state != "running" or prediction is None:
            return 0.0
        return WASTE_FRACTION.get(_v(prediction.predicted_state), 0.0)
    if r.type == ResourceType.EBS:
        return 1.0 if r.state == "available" else 0.0
    if r.type == ResourceType.EIP:
        return 1.0 if r.state == "unassociated" else 0.0
    return 0.0


def latest_predictions(session: Session, as_of: dt.date) -> dict[str, Prediction]:
    """Each resource's most recent prediction with ``run_date <= as_of``."""
    out: dict[str, Prediction] = {}
    for p in session.scalars(select(Prediction).where(Prediction.run_date <= as_of)
                             .order_by(Prediction.run_date)):
        out[p.resource_id] = p
    return out


def resource_costs(session: Session, as_of: dt.date, cfg: Config | None = None) -> list[dict[str, Any]]:
    """Per resource: monthly cost, waste fraction and waste for ``as_of``."""
    cfg = cfg or get_config()
    preds = latest_predictions(session, as_of)
    out = []
    for r in session.scalars(select(Resource).order_by(Resource.id)):
        p = preds.get(r.id)
        cost = monthly_cost(r, cfg)
        wf = waste_fraction(r, p)
        out.append({"resource_id": r.id, "type": r.type.value, "state": r.state,
                    "predicted_state": _v(p.predicted_state) if p else None,
                    "monthly_cost": cost, "waste_fraction": wf, "waste_cost": cost * wf})
    return out


def realised_saving(session: Session, until: dt.datetime, cfg: Config | None = None) -> float:
    """Dollars saved up to ``until`` by recommendations in status ``done`` (pro-rated)."""
    h = (cfg or get_config()).cost.hours_per_month
    total = 0.0
    for rec in session.scalars(select(Recommendation).where(Recommendation.status == RecommendationStatus.DONE,
                                                            Recommendation.executed_at.is_not(None))):
        hours = max(0.0, (until - rec.executed_at).total_seconds() / 3600.0)
        total += (rec.est_monthly_saving or 0.0) * hours / h
    return total


def potential_saving(session: Session) -> float:
    return float(sum(r.est_monthly_saving or 0.0 for r in session.scalars(
        select(Recommendation).where(Recommendation.status == RecommendationStatus.OPEN,
                                     Recommendation.action != ActionType.MONITOR))))


def write_cost_history(session: Session, day: dt.date, cfg: Config | None = None) -> CostHistory:
    """Upsert the ``cost_history`` row of ``day``."""
    cfg = cfg or get_config()
    rows = resource_costs(session, day, cfg)
    by_type: dict[str, dict[str, float]] = defaultdict(lambda: {"cost": 0.0, "waste": 0.0})
    by_state: dict[str, float] = defaultdict(float)
    for x in rows:
        by_type[x["type"]]["cost"] += x["monthly_cost"]
        by_type[x["type"]]["waste"] += x["waste_cost"]
        if x["type"] == "ec2" and x["state"] == "running":
            by_state[x["predicted_state"] or "unknown"] += x["monthly_cost"]
    end = dt.datetime.combine(day, dt.time()) + dt.timedelta(days=1)
    values = dict(total_cost=round(sum(x["monthly_cost"] for x in rows), 6),
                  waste_cost=round(sum(x["waste_cost"] for x in rows), 6),
                  potential_saving=round(potential_saving(session), 6),
                  realised_saving=round(realised_saving(session, end, cfg), 6),
                  details={"by_type": {k: {kk: round(vv, 6) for kk, vv in v.items()} for k, v in by_type.items()},
                           "ec2_cost_by_predicted_state": {k: round(v, 6) for k, v in by_state.items()},
                           "hours_per_month": cfg.cost.hours_per_month})
    ch = session.scalar(select(CostHistory).where(CostHistory.day == day))
    if ch is None:
        ch = CostHistory(day=day, **values)
        session.add(ch)
    else:
        for k, v in values.items():
            setattr(ch, k, v)
    session.flush()
    return ch


def run(session: Session, as_of: dt.date, cfg: Config | None = None) -> dict[str, Any]:
    ch = write_cost_history(session, as_of, cfg)
    return {"day": ch.day.isoformat(), "total_cost": ch.total_cost, "waste_cost": ch.waste_cost,
            "potential_saving": ch.potential_saving, "realised_saving": ch.realised_saving}
