"""GET /api/resources, /api/resources/{id}, /api/resources/{id}/metrics."""
from __future__ import annotations

import datetime as dt
from typing import Literal, Optional

import pandas as pd
from fastapi import APIRouter, Query
from sqlalchemy import func, select

from api import money
from api.deps import error, iso, rnd, rt, v
from api.schemas import MetricsOut, ResourceDetailOut, ResourceOut
from db.models import DailyFeature, Metric, Prediction, Recommendation, RecommendationStatus, Resource
from engine import cost, service
from engine.execute import ACTIONS

router = APIRouter(tags=["resources"])

ACTIVE_REC = (RecommendationStatus.OPEN, RecommendationStatus.APPROVED)


def averages(s, since: dt.datetime, until: dt.datetime) -> dict[str, dict]:
    """7-day CPU / memory / network averages per resource from ``metrics``."""
    q = (select(Metric.resource_id, func.avg(Metric.cpu_avg), func.max(Metric.cpu_max), func.avg(Metric.mem_pct),
                func.avg(Metric.net_kbps))
         .where(Metric.timestamp >= since, Metric.timestamp < until).group_by(Metric.resource_id))
    return {rid: {"cpu_avg_7d": rnd(c, 2), "cpu_max_7d": rnd(cm, 2), "mem_avg_7d": rnd(m, 2),
                  "net_avg_7d": rnd(n, 2)} for rid, c, cm, m, n in s.execute(q)}


def rec_brief(rec: Recommendation) -> dict:
    return {"id": rec.id, "action": v(rec.action), "status": v(rec.status), "risk": v(rec.risk),
            "est_monthly_saving": rec.est_monthly_saving, "target_instance_type": rec.target_instance_type,
            "reason": rec.reason}


def current_recs(s) -> dict[str, Recommendation]:
    """Per resource: its open/approved recommendation, else its most recent one."""
    out: dict[str, Recommendation] = {}
    for rec in s.scalars(select(Recommendation).order_by(Recommendation.updated_at, Recommendation.id)):
        cur = out.get(rec.resource_id)
        if cur is None or cur.status not in ACTIVE_REC or rec.status in ACTIVE_REC:
            out[rec.resource_id] = rec
    return out


def resource_rows(s, runtime) -> list[dict]:
    """Every resource as the API shows it, money already in the display currency."""
    now = runtime.now()
    m = money.current()
    costs = {x["resource_id"]: x for x in cost.resource_costs(s, now.date(), runtime.cfg)}
    preds = cost.latest_predictions(s, now.date())
    avgs = averages(s, now - dt.timedelta(days=7), now)
    recs = current_recs(s)
    rows = []
    for r in s.scalars(select(Resource).order_by(Resource.type, Resource.id)):
        p: Optional[Prediction] = preds.get(r.id)
        c = costs.get(r.id, {})
        t = v(r.type)
        flags = []
        if r.protected:
            flags.append("protected")
        if t == "ec2" and r.has_memory_agent is False:
            flags.append("no_memory_agent")
        if t == "ec2" and r.state != "running":
            flags.append(r.state or "unknown")
        if t == "ebs" and r.state == "available":
            flags.append("unattached")
        if t == "eip" and r.state == "unassociated":
            flags.append("unassociated")
        if t == "rds":
            flags.append("inventory_only")
        if p is not None and v(p.predicted_state) == "collecting":
            flags.append("collecting")
        rec = recs.get(r.id)
        rows.append(money.resource(m, {
            "id": r.id, "type": t, "name": r.name, "instance_type": r.instance_type, "vcpu": r.vcpu,
            "memory_gb": r.memory_gb, "size_gb": r.size_gb, "state": r.state, "region": r.region,
            "availability_zone": r.availability_zone, "tags": r.tags or {}, "protected": bool(r.protected),
            "has_memory_agent": r.has_memory_agent, "hourly_price": r.hourly_price,
            "monthly_cost": c.get("monthly_cost", 0.0), "waste_fraction": c.get("waste_fraction", 0.0),
            "waste_cost": c.get("waste_cost", 0.0),
            "current_state": v(p.current_state) if p else None,
            "predicted_state": v(p.predicted_state) if p else None,
            "confidence": rnd(p.confidence) if p else None,
            "probabilities": p.probabilities if p else None,
            "n_valid_days": p.n_valid_days if p else None,
            "prediction_run_date": iso(p.run_date) if p else None,
            **avgs.get(r.id, {"cpu_avg_7d": None, "cpu_max_7d": None, "mem_avg_7d": None, "net_avg_7d": None}),
            "recommendation": rec_brief(rec) if rec is not None else None,
            "flags": flags,
        }))
    return rows


@router.get("/resources", response_model=list[ResourceOut])
def list_resources(type: Optional[str] = Query(None, description="ec2 | ebs | eip | rds"),
                   state: Optional[str] = Query(None, description="current state class: idle | underutilized | "
                                                                  "active | collecting"),
                   predicted_state: Optional[str] = Query(None, description="idle | underutilized | active | "
                                                                            "collecting"),
                   lifecycle: Optional[str] = Query(None, description="cloud state: running | stopped | available "
                                                                      "| unassociated | ...")):
    """Every resource with its current and predicted state, confidence, monthly cost, waste,
    7-day CPU / memory / network averages and flags (protected, no memory agent, ...).
    Money (``monthly_cost``, ``waste_cost``, ``hourly_price``, the recommendation's saving) is in
    the display currency named by each row's ``currency`` (INR by default, decision F24).
    Filters take comma-separated values."""
    runtime = rt()
    with service.session(runtime) as s:
        rows = resource_rows(s, runtime)

    def keep(row, key, val):
        return val is None or (row[key] or "") in {x.strip() for x in val.split(",")}
    return [r for r in rows if keep(r, "type", type) and keep(r, "current_state", state)
            and keep(r, "predicted_state", predicted_state) and keep(r, "state", lifecycle)]


@router.get("/resources/{resource_id}", response_model=ResourceDetailOut,
            responses={404: {"description": "unknown resource"}})
def get_resource(resource_id: str):
    """One resource (same fields as the list) plus its prediction history, all its
    recommendations and the last 14 ``daily_features`` rows."""
    runtime = rt()
    with service.session(runtime) as s:
        if s.get(Resource, resource_id) is None:
            return error("not_found", f"resource {resource_id} does not exist")
        row = next(r for r in resource_rows(s, runtime) if r["id"] == resource_id)
        row["predictions"] = [{"run_date": iso(p.run_date), "current_state": v(p.current_state),
                               "predicted_state": v(p.predicted_state), "confidence": rnd(p.confidence)}
                              for p in s.scalars(select(Prediction).where(Prediction.resource_id == resource_id)
                                                 .order_by(Prediction.run_date))]
        m = money.current()
        row["recommendations"] = [money.recommendation(m, {**service.recommendation_dict(r),
                                                          "executable": v(r.action) in {a.value for a in ACTIONS}})
                                  for r in s.scalars(select(Recommendation)
                                                     .where(Recommendation.resource_id == resource_id)
                                                     .order_by(Recommendation.id))]
        cols = ["cpu_mean", "cpu_p95", "cpu_max", "mem_mean", "mem_max", "net_mean", "disk_mean", "busy_frac",
                "n_samples"]
        daily = s.scalars(select(DailyFeature).where(DailyFeature.resource_id == resource_id)
                          .order_by(DailyFeature.day.desc()).limit(14)).all()
        row["daily"] = [{"day": iso(d.day), **{c: rnd(getattr(d, c)) for c in cols}} for d in reversed(daily)]
    return row


@router.get("/resources/{resource_id}/metrics", response_model=MetricsOut,
            responses={404: {"description": "unknown resource"}})
def get_metrics(resource_id: str, days: int = Query(14, ge=1, le=60),
                resolution: Literal["hour", "raw"] = "hour"):
    """Samples of the last ``days`` days up to the platform clock, for the charts.
    ``resolution=hour`` (default) averages the 5-minute samples per hour (``cpu_max`` is the
    hourly max); ``raw`` returns every sample."""
    runtime = rt()
    end = runtime.now()
    start = end - dt.timedelta(days=days)
    with service.session(runtime) as s:
        if s.get(Resource, resource_id) is None:
            return error("not_found", f"resource {resource_id} does not exist")
        q = (select(Metric.timestamp, Metric.cpu_avg, Metric.cpu_max, Metric.mem_pct, Metric.net_kbps,
                    Metric.disk_kbps)
             .where(Metric.resource_id == resource_id, Metric.timestamp >= start, Metric.timestamp < end)
             .order_by(Metric.timestamp))
        df = pd.DataFrame(s.execute(q).all(), columns=["t", "cpu_avg", "cpu_max", "mem_pct", "net_kbps", "disk_kbps"])
    if len(df) and resolution == "hour":
        df["t"] = pd.to_datetime(df["t"]).dt.floor("h")
        for c in df.columns[1:]:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
        df = df.groupby("t", as_index=False).agg(cpu_avg=("cpu_avg", "mean"), cpu_max=("cpu_max", "max"),
                                                 mem_pct=("mem_pct", "mean"), net_kbps=("net_kbps", "mean"),
                                                 disk_kbps=("disk_kbps", "mean"))
    points = []
    for row in df.itertuples(index=False):
        points.append({"t": pd.Timestamp(row.t).isoformat(),
                       **{c: (None if pd.isna(getattr(row, c)) else round(float(getattr(row, c)), 3))
                          for c in ("cpu_avg", "cpu_max", "mem_pct", "net_kbps", "disk_kbps")}})
    return {"resource_id": resource_id, "start": start.isoformat(), "end": end.isoformat(),
            "resolution": resolution, "points": points}
