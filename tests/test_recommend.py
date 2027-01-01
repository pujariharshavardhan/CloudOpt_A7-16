"""T5.4: recommendation engine (AC-5.5, F15, F16) on a hand-built DB."""
import datetime as dt

import pytest
from sqlalchemy import func, select

from db.models import Metric, Prediction, Recommendation, Resource, ResourceType
from engine.recommend import OFF_HOURS_FRACTION, office_hours_profile, run

DAY0 = dt.date(2026, 11, 19)                     # a Thursday
T0 = dt.datetime.combine(DAY0, dt.time())
PRICE = {"m5.large": 0.096, "m5.xlarge": 0.192, "t3.nano": 0.0052}


def ec2(session, rid, itype="m5.large", state="idle", conf=0.95, current="idle", protected=False, n_valid=14):
    session.add(Resource(id=rid, type=ResourceType.EC2, instance_type=itype, vcpu=2, memory_gb=8,
                         state="running", hourly_price=PRICE[itype], protected=protected, tags={}))
    session.flush()
    session.add(Prediction(resource_id=rid, run_date=DAY0, current_state=current, predicted_state=state,
                           confidence=None if state == "collecting" else conf, n_valid_days=n_valid))


def rec(session, rid):
    return session.scalar(select(Recommendation).where(Recommendation.resource_id == rid))


@pytest.fixture
def db(session):
    ec2(session, "i-idle95", conf=0.95)
    ec2(session, "i-idle85", conf=0.85)
    ec2(session, "i-idle79", conf=0.79)
    ec2(session, "i-coll", state="collecting", n_valid=10)
    ec2(session, "i-under", itype="m5.xlarge", state="underutilized", conf=0.92)
    ec2(session, "i-under-high", itype="m5.xlarge", state="underutilized", conf=0.81)
    ec2(session, "i-under-bottom", itype="t3.nano", state="underutilized", conf=0.95)
    ec2(session, "i-active", state="active", conf=0.97, current="active")
    ec2(session, "i-prot", conf=0.99, protected=True)
    session.add_all([
        Resource(id="vol-old", type=ResourceType.EBS, instance_type="gp3", size_gb=100, state="available",
                 gb_month_price=0.08, launch_time=T0 - dt.timedelta(days=30), tags={}),
        Resource(id="vol-new", type=ResourceType.EBS, instance_type="gp2", size_gb=50, state="available",
                 gb_month_price=0.10, launch_time=T0 - dt.timedelta(days=2), tags={}),
        Resource(id="eip-1", type=ResourceType.EIP, state="unassociated", hourly_price=0.005, tags={}),
    ])
    session.flush()
    for rid in ["vol-old", "vol-new", "eip-1"]:
        session.add(Prediction(resource_id=rid, run_date=DAY0, current_state="idle", predicted_state="idle",
                               confidence=1.0))
    session.commit()
    return session


def test_one_case_per_action(db):
    out = run(db, DAY0)
    db.commit()
    r = rec(db, "i-idle95")
    assert (r.action.value, r.risk.value, r.status.value) == ("stop_instance", "medium", "open")
    assert r.est_monthly_saving == pytest.approx(0.096 * 730) and r.confidence == 0.95
    assert (rec(db, "i-idle85").action.value, rec(db, "i-idle85").risk.value) == ("stop_instance", "high")
    for rid in ["i-idle79", "i-coll", "i-under-bottom"]:
        assert rec(db, rid).action.value == "monitor" and rec(db, rid).est_monthly_saving == 0
        assert rec(db, rid).risk is None
    assert "0.79" in rec(db, "i-idle79").reason and "10 of 12" in rec(db, "i-coll").reason
    u = rec(db, "i-under")
    assert (u.action.value, u.target_instance_type, u.risk.value) == ("rightsize", "m5.large", "medium")
    assert u.est_monthly_saving == pytest.approx((0.192 - 0.096) * 730)
    assert rec(db, "i-under-high").risk.value == "high"
    v = rec(db, "vol-old")
    assert (v.action.value, v.risk.value) == ("snapshot_delete", "low")
    assert v.est_monthly_saving == pytest.approx(100 * (0.08 - 0.05))
    e = rec(db, "eip-1")
    assert (e.action.value, e.risk.value, e.est_monthly_saving) == ("release_address", "low", pytest.approx(3.65))
    assert rec(db, "vol-new") is None                       # younger than 7 days
    assert rec(db, "i-active") is None                      # active: nothing to do
    assert rec(db, "i-prot") is None and out["protected"] == ["i-prot"]
    assert out["by_action"] == {"stop_instance": 2, "monitor": 3, "rightsize": 2, "snapshot_delete": 1,
                                "release_address": 1}


def test_rerun_updates_in_place(db):
    run(db, DAY0)
    db.commit()
    first = {r.resource_id: r.id for r in db.scalars(select(Recommendation))}
    run(db, DAY0)
    db.commit()
    assert {r.resource_id: r.id for r in db.scalars(select(Recommendation))} == first
    # next day the idle VM is only 0.7 confident -> same row becomes "monitor"
    day1 = DAY0 + dt.timedelta(days=1)
    for p in db.scalars(select(Prediction).where(Prediction.run_date == DAY0)):
        db.add(Prediction(resource_id=p.resource_id, run_date=day1, current_state=p.current_state,
                          predicted_state=p.predicted_state,
                          confidence=0.7 if p.resource_id == "i-idle95" else p.confidence,
                          n_valid_days=p.n_valid_days))
    db.commit()
    run(db, day1)
    db.commit()
    r = rec(db, "i-idle95")
    assert r.id == first["i-idle95"] and r.action.value == "monitor"
    assert db.scalar(select(func.count()).select_from(Recommendation)) == len(first)


def test_stale_open_row_removed_and_approved_untouched(db):
    run(db, DAY0)
    rec(db, "i-idle85").status = "approved"
    db.commit()
    p = db.scalar(select(Prediction).where(Prediction.resource_id == "i-idle95"))
    p.predicted_state, p.current_state = "active", "active"          # now busy -> stop is stale
    p2 = db.scalar(select(Prediction).where(Prediction.resource_id == "i-idle85"))
    p2.confidence = 0.5
    db.commit()
    out = run(db, DAY0)
    db.commit()
    assert rec(db, "i-idle95") is None and out["removed_stale"] == 1
    r = rec(db, "i-idle85")
    assert r.status.value == "approved" and r.action.value == "stop_instance"     # waiting for execution


# ---------------------------------------------------------------- office hours (F15)

def office_metrics(session, rid, busy_at_night=False):
    """14 days of 5-minute samples before T0: in the first week the VM works 09-17 on
    weekdays (cpu 50 %, so those days are Active), at night if ``busy_at_night``; the
    last 7 days are idle."""
    rows = []
    t = T0 - dt.timedelta(days=14)
    while t < T0:
        first_week = t < T0 - dt.timedelta(days=7)
        work = (2 <= t.hour < 6) if busy_at_night else (9 <= t.hour < 17)
        busy = first_week and t.weekday() < 5 and work
        rows.append(Metric(resource_id=rid, timestamp=t, cpu_avg=50.0 if busy else 1.0,
                           cpu_max=50.0 if busy else 1.0, mem_pct=30.0, net_kbps=1.0, disk_kbps=1.0))
        t += dt.timedelta(minutes=5)
    session.add_all(rows)


def test_schedule_shutdown_for_office_hours_vm(session):
    ec2(session, "i-office", conf=0.93)
    ec2(session, "i-night", conf=0.93)
    office_metrics(session, "i-office")
    office_metrics(session, "i-night", busy_at_night=True)
    session.commit()
    prof = office_hours_profile(session, session.get(Resource, "i-office"), T0)
    assert prof["office_share"] == 1.0 and prof["active_days"] == 5
    assert office_hours_profile(session, session.get(Resource, "i-night"), T0)["office_share"] == 0.0
    run(session, DAY0)
    r = rec(session, "i-office")
    assert r.action.value == "schedule_shutdown" and r.risk.value == "medium"
    assert r.est_monthly_saving == pytest.approx(0.096 * 730 * OFF_HOURS_FRACTION)
    assert OFF_HOURS_FRACTION == pytest.approx(108 / 168)
    assert rec(session, "i-night").action.value == "stop_instance"
