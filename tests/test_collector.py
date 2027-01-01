"""T5.1: collector (AC-5.1) on the simulated adapter and an in-memory DB."""
import collections

from sqlalchemy import func, select

from collector.collect import run
from conftest import DAY, needs_data
from db.models import Metric, Resource, ResourceType

pytestmark = needs_data


def n_metrics(session):
    return session.scalar(select(func.count()).select_from(Metric))


def test_first_run_inserts_14_days_and_inventory(session, sim):
    out = run(sim, session)
    session.commit()
    res = {r.id: r for r in session.scalars(select(Resource))}
    types = collections.Counter(r.type for r in res.values())
    assert types == {ResourceType.EC2: 13, ResourceType.EBS: 2, ResourceType.EIP: 1, ResourceType.RDS: 1}
    assert out["resources"] == {"ec2": 13, "ebs": 2, "eip": 1, "rds": 1}

    # 14 calendar days before "now" for every instance, nothing from the future
    days = session.execute(select(Metric.resource_id, func.date(Metric.timestamp)).distinct()).all()
    per = collections.Counter(rid for rid, _ in days)
    assert set(per.values()) == {14} and len(per) == 13
    lo, hi = session.execute(select(func.min(Metric.timestamp), func.max(Metric.timestamp))).one()
    assert lo >= sim.now() - 14 * DAY and hi < sim.now()
    assert out["new_metrics"] == n_metrics(session) > 13 * 14 * 260


def test_resource_rows_carry_shape_price_tags(session, sim):
    run(sim, session)
    i = session.get(Resource, "i-sim-102")
    assert i.vcpu == 4 and i.memory_gb > 15 and i.instance_type == "m5.xlarge"
    assert i.hourly_price == sim.hourly_price("m5.xlarge") and i.state == "running"
    assert i.tags["cloudopt:source-vm"] == "102" and not i.protected and i.has_memory_agent
    assert session.get(Resource, "i-sim-101").protected
    v = session.get(Resource, "vol-sim-0001")
    assert v.size_gb == 100 and v.gb_month_price == 0.08 and v.state == "available"
    assert (sim.now() - v.launch_time).days == 30
    e = session.get(Resource, "eipalloc-sim-0001")
    assert e.state == "unassociated" and e.hourly_price == 0.005 and e.public_ip == "203.0.113.10"
    assert session.get(Resource, "db-sim-orders").hourly_price == 0.068


def test_second_run_inserts_nothing(session, sim):
    run(sim, session)
    session.commit()
    before = n_metrics(session)
    out = run(sim, session)
    session.commit()
    assert out["new_metrics"] == 0 and n_metrics(session) == before
    assert session.scalar(select(func.count()).select_from(Resource)) == 17


def test_advance_one_day_adds_exactly_one_day(session, sim):
    run(sim, session)
    session.commit()
    before = n_metrics(session)
    day0 = sim.today()
    sim.advance(1)
    out = run(sim, session)
    session.commit()
    new = session.execute(select(Metric.resource_id, Metric.timestamp)
                          .where(Metric.timestamp >= sim.now() - DAY)).all()
    assert len(new) == out["new_metrics"] == n_metrics(session) - before
    assert {t.date() for _, t in new} == {day0}
    assert all(260 <= n <= 290 for n in collections.Counter(r for r, _ in new).values())
    # exactly the adapter's samples for that day, no gaps at the boundary
    expect = sim.get_metrics([f"i-sim-{v}" for v in [3, 102]], sim.now() - DAY, sim.now())
    got = [r for r in new if r[0] in ("i-sim-3", "i-sim-102")]
    assert len(got) == len(expect)


def test_incremental_per_resource_and_vanished_resources(session, sim):
    run(sim, session)
    session.commit()
    sim.stop_instance("i-sim-3", dry_run=False)
    sim.create_snapshot("vol-sim-0001", dry_run=False)
    sim.delete_volume("vol-sim-0001", dry_run=False)
    sim.release_address("eipalloc-sim-0001", dry_run=False)
    sim.advance(1)
    out = run(sim, session)
    session.commit()
    assert out["new_metrics_per_resource"]["i-sim-3"] == 0          # stopped: no samples
    assert out["new_metrics_per_resource"]["i-sim-21"] > 0
    assert session.get(Resource, "i-sim-3").state == "stopped"
    assert session.get(Resource, "vol-sim-0001").state == "deleted"
    assert session.get(Resource, "eipalloc-sim-0001").state == "released"
    sim.start_instance("i-sim-3", dry_run=False)
    sim.advance(0, hours=6)                                         # advance(days=1.0, hours=0) default
    out = run(sim, session)
    assert 60 <= out["new_metrics_per_resource"]["i-sim-3"] <= 73    # 6 h of 5-minute samples


def test_missing_memory_agent_flag(session, sim, monkeypatch):
    real = sim.get_metrics

    def no_mem(ids, start, end):
        import dataclasses
        return [dataclasses.replace(r, mem_pct=None) if r.resource_id == "i-sim-21" else r
                for r in real(ids, start, end)]
    monkeypatch.setattr(sim, "get_metrics", no_mem)
    run(sim, session)
    assert session.get(Resource, "i-sim-21").has_memory_agent is False
    assert session.get(Resource, "i-sim-3").has_memory_agent is True
    assert session.scalar(select(func.count()).select_from(Metric)
                          .where(Metric.resource_id == "i-sim-21", Metric.mem_pct.is_not(None))) == 0
