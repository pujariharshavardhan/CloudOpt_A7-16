"""Recommendation engine (AC-5.5, Guide A6, §9.7, F15, F16).

    from engine.recommend import run
    summary = run(session, as_of, adapter=adapter)    # after engine.analyse.run; caller commits

For every prediction of ``as_of`` (``tau`` from the model bundle / ``config.model.tau``):

=====================================  =========================================================
EC2, predicted Idle, conf >= tau        ``stop_instance`` -- or ``schedule_shutdown`` when the
                                        office-hours rule holds (below)
EC2, predicted Underutilized, >= tau    ``rightsize`` to ``catalog.next_smaller`` (same family);
                                        none smaller -> ``monitor``
EC2, predicted Active, >= tau           no recommendation
EC2, conf < tau or ``collecting``       ``monitor``
EBS volume unattached, > 7 days old     ``snapshot_delete`` (younger: none)
Elastic IP unassociated                 ``release_address``
protected tag (``Environment=production``)  never a recommendation; listed as ``protected``
=====================================  =========================================================

Office-hours rule (F15), from the ``metrics`` table over the 14 history days: at least
70 % of the busy samples (``cpu_avg > thresholds.idle_cpu_pct``) fall on weekdays
08:00-20:00, the 7-day label (``current_state``) is Idle, and at least 2 of the 14 history
days are Active by the single-day A3 rule. Times are the platform's naive-UTC clock
(no time zone is configured; with the simulated adapter they are the replayed trace's
UTC times).

Estimated monthly saving: stop = monthly cost; schedule_shutdown = monthly cost x the
off-hours share of a week (108 / 168 h); rightsize = (current - target hourly price) x 730;
snapshot_delete = size x (volume GB-month - snapshot GB-month price), i.e. net of keeping
the snapshot; release_address = EIP hourly x 730; monitor = 0.

Risk (F16): low for volume / EIP actions; medium for stop / schedule / rightsize with
confidence >= 0.9; high for 0.8 <= confidence < 0.9; none for ``monitor``.

One **open** recommendation per resource, updated in place by later runs; an open row
whose resource no longer warrants one (now Active, protected, gone, not analysed today)
is deleted. A resource with an ``approved`` recommendation waiting for execution is left
alone.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cloudopt.aws.catalog import bundled_hourly_price, next_smaller, snapshot_gb_month_price
from cloudopt.config import Config, get_config
from db.models import (ActionType, Prediction, Recommendation, RecommendationStatus, Resource, ResourceType,
                       Risk, utcnow)
from engine.cost import monthly_cost
from engine.rules import ACTIVE, label_arrays

OFFICE_START, OFFICE_END = 8, 20            # 08:00-20:00, weekdays
OFFICE_SHARE_MIN = 0.70
MIN_ACTIVE_DAYS = 2
VOLUME_MIN_AGE_DAYS = 7
OFF_HOURS_FRACTION = (168 - 5 * (OFFICE_END - OFFICE_START)) / 168      # 108 / 168


@dataclass
class Proposal:
    action: ActionType
    saving: float = 0.0
    confidence: Optional[float] = None
    risk: Optional[Risk] = None
    target: Optional[str] = None
    reason: str = ""


def _v(x):
    return None if x is None else getattr(x, "value", x)


def risk_for(action: ActionType, confidence: Optional[float]) -> Optional[Risk]:
    if action in (ActionType.SNAPSHOT_DELETE, ActionType.RELEASE_ADDRESS):
        return Risk.LOW
    if action == ActionType.MONITOR:
        return None
    return Risk.MEDIUM if (confidence or 0) >= 0.9 else Risk.HIGH


# ---------------------------------------------------------------------------- office hours

def office_hours_profile(session: Session, r: Resource, t: dt.datetime,
                         cfg: Config | None = None) -> dict[str, Any]:
    """Share of busy samples in weekday office hours and Active history days (F15)."""
    from engine.analyse import metrics_frame
    from ml.data import daily_rows, prepare_daily
    cfg = cfg or get_config()
    df = metrics_frame(session, r, t - dt.timedelta(days=cfg.windows.history_days), t)
    if df.empty:
        return {"busy_samples": 0, "office_share": 0.0, "active_days": 0}
    busy = df[df["cpu_pct"] > cfg.thresholds.idle_cpu_pct]
    ts = busy["ts"].dt
    in_office = (ts.dayofweek < 5) & (ts.hour >= OFFICE_START) & (ts.hour < OFFICE_END)
    daily = prepare_daily(daily_rows(df))
    active_days = sum(
        label_arrays(np.array([d.cpu_p95]), np.array([d.net_mean]), np.array([d.mem_max]), d.cores,
                     cfg.thresholds) == ACTIVE for d in daily.itertuples())
    return {"busy_samples": int(len(busy)),
            "office_share": float(in_office.mean()) if len(busy) else 0.0,
            "active_days": int(active_days)}


def office_hours_only(session: Session, r: Resource, p: Prediction, t: dt.datetime,
                      cfg: Config | None = None) -> tuple[bool, dict]:
    prof = office_hours_profile(session, r, t, cfg)
    ok = (_v(p.current_state) == "idle" and prof["busy_samples"] > 0
          and prof["office_share"] >= OFFICE_SHARE_MIN and prof["active_days"] >= MIN_ACTIVE_DAYS)
    return ok, prof


# ---------------------------------------------------------------------------- proposals

def propose(session: Session, r: Resource, p: Prediction, as_of: dt.date, tau: float,
            price_fn=None, cfg: Config | None = None) -> Optional[Proposal]:
    """The recommendation a resource deserves today, or None."""
    cfg = cfg or get_config()
    price_fn = price_fn or bundled_hourly_price
    t = dt.datetime.combine(as_of, dt.time())
    hours = cfg.cost.hours_per_month

    if r.type == ResourceType.EBS:
        if r.state != "available" or r.launch_time is None:
            return None
        age = (t - r.launch_time).total_seconds() / 86400
        if age <= VOLUME_MIN_AGE_DAYS:
            return None
        saving = (r.size_gb or 0) * max(0.0, (r.gb_month_price or 0) - snapshot_gb_month_price())
        return Proposal(ActionType.SNAPSHOT_DELETE, saving, 1.0, Risk.LOW,
                        reason=f"unattached for {age:.0f} days; snapshot kept, volume deleted")
    if r.type == ResourceType.EIP:
        if r.state != "unassociated":
            return None
        return Proposal(ActionType.RELEASE_ADDRESS, (r.hourly_price or 0) * hours, 1.0, Risk.LOW,
                        reason="Elastic IP not associated with any instance")
    if r.type != ResourceType.EC2:
        return None

    state, conf = _v(p.predicted_state), p.confidence
    if state == "collecting":
        return Proposal(ActionType.MONITOR, 0.0, None, None,
                        reason=f"collecting data: {p.n_valid_days or 0} of "
                               f"{cfg.windows.min_valid_history_days} valid days needed")
    if conf is None or conf < tau:
        return Proposal(ActionType.MONITOR, 0.0, conf, None,
                        reason=f"predicted {state} with confidence {conf:.2f} < tau {tau:.2f}")
    cost = monthly_cost(r, cfg)
    if state == "idle":
        office, prof = office_hours_only(session, r, p, t, cfg)
        if office:
            return Proposal(ActionType.SCHEDULE_SHUTDOWN, cost * OFF_HOURS_FRACTION, conf,
                            risk_for(ActionType.SCHEDULE_SHUTDOWN, conf),
                            reason=f"idle this week but busy only in office hours "
                                   f"({prof['office_share']:.0%} of busy samples, {prof['active_days']} "
                                   f"active days in 14): stop nightly and at weekends")
        return Proposal(ActionType.STOP_INSTANCE, cost, conf, risk_for(ActionType.STOP_INSTANCE, conf),
                        reason=f"predicted idle next week (confidence {conf:.2f})")
    if state == "underutilized":
        target = next_smaller(r.instance_type) if r.instance_type else None
        cur_p = r.hourly_price if r.hourly_price is not None else price_fn(r.instance_type)
        tgt_p = price_fn(target) if target else None
        if target is None or tgt_p is None or cur_p is None:
            return Proposal(ActionType.MONITOR, 0.0, conf, None,
                            reason=f"underutilized but no smaller type than {r.instance_type} in its family")
        return Proposal(ActionType.RIGHTSIZE, (cur_p - tgt_p) * hours, conf, risk_for(ActionType.RIGHTSIZE, conf),
                        target=target, reason=f"predicted underutilized (confidence {conf:.2f}): "
                                              f"{r.instance_type} -> {target}")
    return None                                                       # active: nothing to do


# ---------------------------------------------------------------------------- run

def run(session: Session, as_of: dt.date, adapter=None, tau: float | None = None,
        cfg: Config | None = None) -> dict[str, Any]:
    """Create / update / drop open recommendations from the predictions of ``as_of``."""
    cfg = cfg or get_config()
    tau = cfg.model.tau if tau is None else tau
    price_fn = adapter.hourly_price if adapter is not None else None
    preds = {p.resource_id: p for p in session.scalars(select(Prediction).where(Prediction.run_date == as_of))}
    open_recs = {r.resource_id: r for r in session.scalars(
        select(Recommendation).where(Recommendation.status == RecommendationStatus.OPEN))}
    approved = set(session.scalars(select(Recommendation.resource_id).where(
        Recommendation.status == RecommendationStatus.APPROVED)))

    protected, kept = [], set()
    for rid, p in preds.items():
        r = session.get(Resource, rid)
        if r is None:
            continue
        if r.protected:
            protected.append(rid)
            continue
        if rid in approved:
            continue
        prop = propose(session, r, p, as_of, tau, price_fn, cfg)
        if prop is None:
            continue
        rec = open_recs.get(rid)
        if rec is None:
            rec = Recommendation(resource_id=rid, status=RecommendationStatus.OPEN)
            session.add(rec)
        rec.prediction_id = p.id
        rec.action = prop.action
        rec.target_instance_type = prop.target
        rec.est_monthly_saving = round(prop.saving, 6)
        rec.confidence = prop.confidence
        rec.risk = prop.risk
        rec.reason = prop.reason
        rec.updated_at = utcnow()
        kept.add(rid)

    stale = [rec.id for rid, rec in open_recs.items() if rid not in kept]
    if stale:
        session.execute(delete(Recommendation).where(Recommendation.id.in_(stale)))
    session.flush()
    opened = session.scalars(select(Recommendation).where(Recommendation.status == RecommendationStatus.OPEN)).all()
    counts = Counter(_v(r.action) for r in opened)
    return {"run_date": as_of.isoformat(), "tau": tau, "open": len(opened), "by_action": dict(counts),
            "potential_saving": round(sum(r.est_monthly_saving for r in opened), 6),
            "protected": sorted(protected), "removed_stale": len(stale)}
