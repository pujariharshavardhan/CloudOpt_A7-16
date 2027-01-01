"""T5.3: cost estimator (AC-5.4) -- hand cases on a hand-built DB (no trace data needed)."""
import datetime as dt

import pytest
from sqlalchemy import func, select

from db.models import CostHistory, Prediction, Recommendation, Resource, ResourceType
from engine.cost import monthly_cost, realised_saving, resource_costs, waste_fraction, write_cost_history

DAY0 = dt.date(2026, 11, 19)
M5L, GP3, EIP = 0.096, 0.08, 0.005


def ec2(rid, price=M5L, state="running", vcpu=2):
    return Resource(id=rid, type=ResourceType.EC2, instance_type="m5.large", vcpu=vcpu, state=state,
                    hourly_price=price, tags={})


def pred(rid, state, day=DAY0, conf=0.9):
    return Prediction(resource_id=rid, run_date=day, current_state=None, predicted_state=state, confidence=conf)


@pytest.fixture
def db(session):
    session.add_all([
        ec2("i-idle"), ec2("i-under"), ec2("i-active"), ec2("i-new"), ec2("i-stopped", state="stopped"),
        ec2("i-noprice", price=None, vcpu=4),
        Resource(id="vol-1", type=ResourceType.EBS, instance_type="gp3", size_gb=100, state="available",
                 gb_month_price=GP3, tags={}),
        Resource(id="vol-2", type=ResourceType.EBS, instance_type="gp3", size_gb=10, state="in-use",
                 gb_month_price=GP3, tags={}),
        Resource(id="eip-1", type=ResourceType.EIP, state="unassociated", hourly_price=EIP, tags={}),
        Resource(id="db-1", type=ResourceType.RDS, instance_type="db.t3.medium", state="available",
                 hourly_price=0.068, tags={}),
    ])
    session.flush()
    session.add_all([pred("i-idle", "idle"), pred("i-under", "underutilized"), pred("i-active", "active"),
                     pred("i-new", "collecting", conf=None), pred("i-noprice", "idle"),
                     pred("i-under", "idle", day=DAY0 - dt.timedelta(days=1))])
    session.commit()
    return session


def test_hand_cases(db):
    c = {x["resource_id"]: x for x in resource_costs(db, DAY0)}
    assert c["i-idle"]["monthly_cost"] == pytest.approx(730 * M5L) == pytest.approx(70.08)
    assert c["i-idle"]["waste_cost"] == pytest.approx(70.08)
    assert c["i-under"]["waste_cost"] == pytest.approx(35.04)              # half, today's prediction wins
    assert c["i-active"]["waste_cost"] == 0 and c["i-new"]["waste_cost"] == 0
    assert c["i-stopped"]["monthly_cost"] == 0
    assert c["i-noprice"]["monthly_cost"] == pytest.approx(4 * 0.048 * 730)  # study price fallback
    assert c["vol-1"]["monthly_cost"] == c["vol-1"]["waste_cost"] == pytest.approx(100 * GP3) == pytest.approx(8.0)
    assert c["vol-2"]["monthly_cost"] == pytest.approx(0.8) and c["vol-2"]["waste_cost"] == 0
    assert c["eip-1"]["waste_cost"] == pytest.approx(EIP * 730) == pytest.approx(3.65)
    assert c["db-1"]["monthly_cost"] == pytest.approx(0.068 * 730) and c["db-1"]["waste_cost"] == 0


def test_gone_resources_cost_nothing():
    r = Resource(id="vol-x", type=ResourceType.EBS, size_gb=100, gb_month_price=GP3, state="deleted")
    assert monthly_cost(r) == 0 and waste_fraction(r, None) == 0


def test_cost_history_row_and_upsert(db):
    ch = write_cost_history(db, DAY0)
    db.commit()
    costs = resource_costs(db, DAY0)
    assert ch.total_cost == pytest.approx(sum(x["monthly_cost"] for x in costs))
    assert ch.waste_cost == pytest.approx(70.08 + 35.04 + 4 * 0.048 * 730 + 8.0 + 3.65)
    assert ch.realised_saving == 0 and ch.potential_saving == 0
    assert ch.details["by_type"]["ebs"]["waste"] == pytest.approx(8.0)
    write_cost_history(db, DAY0)
    db.commit()
    assert db.scalar(select(func.count()).select_from(CostHistory)) == 1


def test_realised_saving_prorates_from_execution(db):
    executed = dt.datetime.combine(DAY0, dt.time(12, 0))
    db.add_all([
        Recommendation(resource_id="i-idle", action="stop_instance", est_monthly_saving=73.0, status="done",
                       executed_at=executed),
        Recommendation(resource_id="i-under", action="rightsize", est_monthly_saving=1000.0, status="undone",
                       executed_at=executed),
        Recommendation(resource_id="vol-1", action="snapshot_delete", est_monthly_saving=50.0, status="open"),
        Recommendation(resource_id="i-new", action="monitor", est_monthly_saving=0.0, status="open"),
    ])
    db.commit()
    # 12 h on the execution day: 73 x 12 / 730 = 1.2; nothing before execution
    assert write_cost_history(db, DAY0).realised_saving == pytest.approx(1.2)
    assert realised_saving(db, executed - dt.timedelta(hours=5)) == 0
    day9 = DAY0 + dt.timedelta(days=9)
    ch = write_cost_history(db, day9)                       # 12 h + 9 days = 228 h -> 22.8
    assert ch.realised_saving == pytest.approx(73.0 * 228 / 730)
    assert ch.potential_saving == pytest.approx(50.0)       # open, actionable only
