"""Collector (AC-5.1): inventory + 5-minute metrics from a ``CloudAdapter`` into the database.

    from collector.collect import run
    summary = run(adapter, session)          # caller commits (engine.service does)

* **Inventory** -- every EC2 instance, EBS volume, Elastic IP and RDS instance is upserted
  into ``resources`` (type, instance_type, vcpu, memory_gb, size_gb, state, launch_time,
  region, tags, protected flag, prices). Prices are cached in the row and only asked again
  when the type changes (the Boto3 adapter's Pricing API calls are slow). Resources that
  no longer appear are kept (history, actions_log) with state ``terminated`` / ``deleted`` /
  ``released``.
* **Metrics** -- per EC2 instance: the first run fetches ``windows.history_days`` (14) days
  before ``now``; later runs fetch from the last stored timestamp of that resource. Rows
  whose ``(resource_id, timestamp)`` already exist are skipped, so running twice inserts
  nothing (idempotent). ``has_memory_agent`` = at least one fetched sample has ``mem_pct``
  (AC-4.5).

Time comes from ``cloudopt.clock.now_of(adapter)`` (the simulated clock in simulated mode).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from cloudopt.aws.base import CloudAdapter
from cloudopt.aws.catalog import eip_idle_hourly
from cloudopt.clock import now_of
from cloudopt.config import Config, get_config
from db.models import Metric, Resource, ResourceType

GONE_STATE = {ResourceType.EC2: "terminated", ResourceType.EBS: "deleted",
              ResourceType.EIP: "released", ResourceType.RDS: "deleted"}
GONE_STATES = set(GONE_STATE.values())
EPS = dt.timedelta(microseconds=1)


def _protected(tags: dict, cfg: Config) -> bool:
    t = cfg.aws.protected_tag
    return tags.get(t.key) == t.value


def _upsert(session: Session, rid: str, values: dict[str, Any]) -> Resource:
    r = session.get(Resource, rid)
    if r is None:
        r = Resource(id=rid, **values)
        session.add(r)
    else:
        for k, v in values.items():
            setattr(r, k, v)
    return r


def _cached_price(r: Resource | None, type_name: str | None, attr: str, fetch) -> float | None:
    """Reuse the stored price unless the type changed (Pricing API result cache, AC-4.4)."""
    if r is not None and r.instance_type == type_name and getattr(r, attr) is not None:
        return getattr(r, attr)
    return fetch(type_name) if type_name else None


def sync_inventory(adapter: CloudAdapter, session: Session, cfg: Config | None = None) -> dict[str, int]:
    """Upsert every resource the adapter lists; mark vanished ones. Returns counts per type."""
    cfg = cfg or get_config()
    seen: dict[ResourceType, set[str]] = defaultdict(set)

    for i in adapter.list_instances():
        old = session.get(Resource, i.instance_id)
        _upsert(session, i.instance_id, dict(
            type=ResourceType.EC2, name=i.name, instance_type=i.instance_type, vcpu=i.vcpu,
            memory_gb=i.memory_gb, state=i.state, launch_time=i.launch_time, region=i.region,
            availability_zone=i.availability_zone, tags=dict(i.tags), protected=_protected(i.tags, cfg),
            hourly_price=_cached_price(old, i.instance_type, "hourly_price", adapter.hourly_price)))
        seen[ResourceType.EC2].add(i.instance_id)

    for v in adapter.list_volumes():
        old = session.get(Resource, v.volume_id)
        _upsert(session, v.volume_id, dict(
            type=ResourceType.EBS, name=v.tags.get("Name"), instance_type=v.volume_type,
            size_gb=float(v.size_gb), state=v.state, launch_time=v.create_time, region=v.region,
            availability_zone=v.availability_zone, tags=dict(v.tags), attached_to=v.attached_instance_id,
            protected=_protected(v.tags, cfg),
            gb_month_price=_cached_price(old, v.volume_type, "gb_month_price", adapter.volume_gb_month_price)))
        seen[ResourceType.EBS].add(v.volume_id)

    for a in adapter.list_addresses():
        _upsert(session, a.allocation_id, dict(
            type=ResourceType.EIP, name=a.tags.get("Name") or a.public_ip, instance_type=None,
            state="associated" if a.associated else "unassociated", region=a.region, tags=dict(a.tags),
            attached_to=a.instance_id, public_ip=a.public_ip, protected=_protected(a.tags, cfg),
            hourly_price=eip_idle_hourly()))       # bundled: AWS public-IPv4 charge (F12)
        seen[ResourceType.EIP].add(a.allocation_id)

    for d in adapter.list_db_instances():
        old = session.get(Resource, d.db_instance_id)
        _upsert(session, d.db_instance_id, dict(
            type=ResourceType.RDS, name=d.db_instance_id, instance_type=d.db_instance_class,
            size_gb=float(d.allocated_storage_gb) if d.allocated_storage_gb is not None else None,
            state=d.status, launch_time=d.create_time, region=d.region, tags=dict(d.tags),
            protected=_protected(d.tags, cfg),
            hourly_price=_cached_price(old, d.db_instance_class, "hourly_price", adapter.hourly_price)))
        seen[ResourceType.RDS].add(d.db_instance_id)

    session.flush()
    for r in session.scalars(select(Resource)):
        if r.id not in seen[r.type] and r.state not in GONE_STATES:
            r.state = GONE_STATE[r.type]
    session.flush()
    return {t.value: len(seen[t]) for t in ResourceType}


def collect_metrics(adapter: CloudAdapter, session: Session, now: dt.datetime | None = None,
                    history_days: int | None = None) -> dict[str, int]:
    """Fetch new samples for every known EC2 instance; returns new rows per resource."""
    now = now or now_of(adapter)
    history_days = get_config().windows.history_days if history_days is None else history_days
    ids = list(session.scalars(select(Resource.id).where(Resource.type == ResourceType.EC2,
                                                          Resource.state.not_in(GONE_STATES))))
    last = dict(session.execute(select(Metric.resource_id, func.max(Metric.timestamp))
                                .where(Metric.resource_id.in_(ids)).group_by(Metric.resource_id)).all())
    groups: dict[dt.datetime, list[str]] = defaultdict(list)     # one adapter call per start time
    for rid in ids:
        groups[last[rid] + EPS if rid in last else now - dt.timedelta(days=history_days)].append(rid)

    inserted: dict[str, int] = {rid: 0 for rid in ids}
    for start, rids in groups.items():
        if start >= now:
            continue
        rows = adapter.get_metrics(rids, start, now)
        existing = set(session.execute(select(Metric.resource_id, Metric.timestamp)
                                       .where(Metric.resource_id.in_(rids), Metric.timestamp >= start)).all())
        new, has_mem = [], defaultdict(bool)
        for m in rows:
            key = (m.resource_id, m.timestamp)
            if key in existing:
                continue
            existing.add(key)
            has_mem[m.resource_id] |= m.mem_pct is not None
            new.append({"resource_id": m.resource_id, "timestamp": m.timestamp, "cpu_avg": m.cpu_avg,
                        "cpu_max": m.cpu_max, "mem_pct": m.mem_pct, "net_kbps": m.net_kbps,
                        "disk_kbps": m.disk_kbps})
            inserted[m.resource_id] += 1
        if new:
            session.execute(insert(Metric), new)
        for rid in has_mem.keys() | {m["resource_id"] for m in new}:
            session.get(Resource, rid).has_memory_agent = has_mem[rid]
    session.flush()
    return inserted


def run(adapter: CloudAdapter, db: Session, cfg: Config | None = None,
        now: dt.datetime | None = None) -> dict[str, Any]:
    """One collection pass (AC-5.1): inventory, then metrics. The caller commits."""
    now = now or now_of(adapter)
    counts = sync_inventory(adapter, db, cfg)
    per = collect_metrics(adapter, db, now=now)
    out = {"collected_at": now.isoformat(), "resources": counts,
           "new_metrics": int(sum(per.values())), "new_metrics_per_resource": per}
    sources = getattr(adapter, "price_sources", None)       # Boto3Adapter: pricing-api | bundled | none
    if sources:
        out["price_sources"] = {f"{k}:{n}": v for (k, n), v in sorted(sources.items())}
    return out
