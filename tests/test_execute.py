"""T5.5: executor and undo (AC-5.6, O7) -- every branch on the simulated adapter."""
import datetime as dt

import pytest
from sqlalchemy import select

from collector.collect import sync_inventory
from conftest import needs_data
from db.models import ActionLog, Recommendation, Resource
from engine.cost import realised_saving
from engine.execute import ActionError, approve, execute, log_dict, reject, undo

pytestmark = needs_data
BY = "Ram"


@pytest.fixture
def db(session, sim):
    sync_inventory(sim, session)              # inventory only: actions need no metrics
    session.commit()
    return session


def make_rec(db, rid, action, status="approved", target=None, saving=50.0):
    r = Recommendation(resource_id=rid, action=action, status=status, target_instance_type=target,
                       est_monthly_saving=saving, confidence=0.95, risk="medium")
    db.add(r)
    db.flush()
    return r


def sim_state(sim, iid):
    return next(i for i in sim.list_instances() if i.instance_id == iid)


# ---------------------------------------------------------------- refusals

def test_refuses_unless_approved(db, sim):
    for st in ["open", "rejected", "done", "failed", "undone"]:
        rec = make_rec(db, "i-sim-3", "stop_instance", status=st)
        with pytest.raises(ActionError) as e:
            execute(db, sim, rec.id, BY)
        assert e.value.code == "not_approved"
    assert sim.calls == [] and db.scalars(select(ActionLog)).all() == []


def test_refuses_protected(db, sim):
    assert db.get(Resource, "i-sim-101").protected
    rec = make_rec(db, "i-sim-101", "stop_instance")
    with pytest.raises(ActionError) as e:
        execute(db, sim, rec.id, BY)
    assert e.value.code == "protected" and sim.calls == []
    assert rec.status == "approved" and sim_state(sim, "i-sim-101").state == "running"
    with pytest.raises(ActionError):
        approve(db, make_rec(db, "i-sim-101", "stop_instance", status="open").id, BY)


def test_monitor_not_executable(db, sim):
    rec = make_rec(db, "i-sim-3", "monitor", status="open")
    with pytest.raises(ActionError) as e:
        approve(db, rec.id, BY)
    assert e.value.code == "not_executable"


def test_dry_run_failure_makes_no_real_call(db, sim):
    sim.denied_actions.add("stop_instance")
    rec = make_rec(db, "i-sim-3", "stop_instance")
    log = execute(db, sim, rec.id, BY)
    assert sim.calls == [("stop_instance", "i-sim-3", True)]
    assert log.result == "dry_run_failed" and log.dry_run_ok is False and "UnauthorizedOperation" in log.message
    assert rec.status.value == "failed" and sim_state(sim, "i-sim-3").state == "running"
    with pytest.raises(ActionError) as e:
        undo(db, sim, log.id, BY)
    assert e.value.code == "not_undoable"


# ---------------------------------------------------------------- approve / reject

def test_approve_reject_transitions(db, sim):
    rec = make_rec(db, "i-sim-3", "stop_instance", status="open")
    approve(db, rec.id, BY, now=dt.datetime(2026, 11, 19, 9))
    assert rec.status.value == "approved" and rec.decided_by == BY and rec.decided_at.hour == 9
    reject(db, rec.id, "Kanishka")
    assert rec.status.value == "rejected" and rec.decided_by == "Kanishka"
    with pytest.raises(ActionError):
        approve(db, rec.id, BY)
    with pytest.raises(ActionError) as e:
        approve(db, 999, BY)
    assert e.value.code == "not_found"


# ---------------------------------------------------------------- actions + undo

def test_stop_and_undo(db, sim):
    rec = make_rec(db, "i-sim-3", "stop_instance", saving=73.0)
    log = execute(db, sim, rec.id, BY)
    assert sim.calls == [("stop_instance", "i-sim-3", True), ("stop_instance", "i-sim-3", False)]
    assert log.result == "success" and log.dry_run_ok and log.executed_by == BY
    assert log.previous_state["state"] == "running" and log.undo_info["undo"] == "start_instance"
    assert rec.status.value == "done" and rec.executed_at == sim.now()
    assert sim_state(sim, "i-sim-3").state == "stopped" and db.get(Resource, "i-sim-3").state == "stopped"
    # realised saving bookkeeping: pro-rated from the execution time
    assert realised_saving(db, sim.now() + dt.timedelta(hours=10)) == pytest.approx(73.0 * 10 / 730)

    sim.advance(1)
    undo(db, sim, log.id, BY)
    assert sim_state(sim, "i-sim-3").state == "running" and db.get(Resource, "i-sim-3").state == "running"
    assert log.undone_by == BY and log.undone_at == sim.now() and rec.status.value == "undone"
    assert realised_saving(db, sim.now()) == 0                                   # undone -> not counted
    assert log_dict(log)["undone_at"] is not None
    with pytest.raises(ActionError) as e:
        undo(db, sim, log.id, BY)
    assert e.value.code == "already_undone"


def test_rightsize_and_undo(db, sim):
    rec = make_rec(db, "i-sim-102", "rightsize", target="m5.large")
    log = execute(db, sim, rec.id, BY)
    assert [c[0] for c in sim.calls] == ["stop_instance"] * 2 + ["modify_instance_type"] * 2 + ["start_instance"] * 2
    assert [c[2] for c in sim.calls] == [True, False] * 3                      # dry run before every real call
    i = sim_state(sim, "i-sim-102")
    assert (i.instance_type, i.state) == ("m5.large", "running")
    r = db.get(Resource, "i-sim-102")
    assert (r.instance_type, r.state, r.hourly_price) == ("m5.large", "running", 0.096)
    assert log.previous_state["instance_type"] == "m5.xlarge" and log.undo_info["previous_type"] == "m5.xlarge"

    undo(db, sim, log.id, BY)
    i = sim_state(sim, "i-sim-102")
    assert (i.instance_type, i.state) == ("m5.xlarge", "running")
    assert (r.instance_type, r.hourly_price) == ("m5.xlarge", 0.192) and rec.status.value == "undone"


def test_rightsize_failure_midway_rolls_back(db, sim):
    sim.denied_actions.add("modify_instance_type")
    rec = make_rec(db, "i-sim-102", "rightsize", target="m5.large")
    log = execute(db, sim, rec.id, BY)
    assert log.result == "failed" and rec.status.value == "failed"
    i = sim_state(sim, "i-sim-102")
    assert (i.instance_type, i.state) == ("m5.xlarge", "running")              # started again, old type
    assert db.get(Resource, "i-sim-102").state == "running"
    assert log.undo_info["steps"][-1]["step"] == "rollback:start_instance"


def test_snapshot_delete_and_undo(db, sim):
    rec = make_rec(db, "vol-sim-0001", "snapshot_delete", saving=3.0)
    log = execute(db, sim, rec.id, BY)
    assert [c[0] for c in sim.calls] == ["create_snapshot"] * 2 + ["delete_volume"] * 2
    snap = log.undo_info["snapshot_id"]
    assert snap == "snap-sim-0001" and sim.snapshots[snap]["state"] == "completed"
    assert "vol-sim-0001" not in [v.volume_id for v in sim.list_volumes()]
    assert db.get(Resource, "vol-sim-0001").state == "deleted"

    undo(db, sim, log.id, BY)
    new_id = log.undo_info["restored_volume_id"]
    vol = next(v for v in sim.list_volumes() if v.volume_id == new_id)
    assert vol.size_gb == 100 and vol.volume_type == "gp3" and vol.unattached
    assert db.get(Resource, new_id).size_gb == 100 and rec.status.value == "undone"


def test_snapshot_not_completed_keeps_volume(db, sim, monkeypatch):
    real = sim.create_snapshot

    def pending(volume_id, dry_run=True, description=""):
        r = real(volume_id, dry_run=dry_run, description=description)
        if not dry_run:
            r.details["state"] = "pending"
        return r
    monkeypatch.setattr(sim, "create_snapshot", pending)
    rec = make_rec(db, "vol-sim-0001", "snapshot_delete")
    log = execute(db, sim, rec.id, BY)
    assert log.result == "failed" and "SnapshotNotCompleted" in log.message
    assert "vol-sim-0001" in [v.volume_id for v in sim.list_volumes()]
    assert all(c[0] != "delete_volume" for c in sim.calls)


def test_release_address_undo_unsupported(db, sim):
    rec = make_rec(db, "eipalloc-sim-0001", "release_address", saving=3.65)
    log = execute(db, sim, rec.id, BY)
    assert log.result == "success" and sim.list_addresses() == []
    assert db.get(Resource, "eipalloc-sim-0001").state == "released"
    assert log_dict(log)["undo_supported"] is False
    with pytest.raises(ActionError) as e:
        undo(db, sim, log.id, BY)
    assert e.value.code == "unsupported" and rec.status.value == "done"


def test_schedule_shutdown_outside_office_hours_stops_now(db, sim):
    assert sim.now().hour == 0                                   # midnight: outside office hours
    rec = make_rec(db, "i-sim-21", "schedule_shutdown")
    log = execute(db, sim, rec.id, BY)
    assert log.undo_info["schedule"] == {"stop_at": "20:00", "start_at": "08:00", "days": "Mon-Fri",
                                         "timezone": "UTC"}
    assert log.undo_info["stopped_now"] and sim_state(sim, "i-sim-21").state == "stopped"
    undo(db, sim, log.id, BY)
    assert sim_state(sim, "i-sim-21").state == "running" and rec.status.value == "undone"


def test_schedule_shutdown_in_office_hours_only_stores_schedule(db, sim):
    sim.advance(0, hours=10)                                     # Thursday 10:00
    rec = make_rec(db, "i-sim-21", "schedule_shutdown")
    log = execute(db, sim, rec.id, BY)
    assert log.result == "success" and not log.undo_info["stopped_now"] and sim.calls == []
    assert sim_state(sim, "i-sim-21").state == "running"
    undo(db, sim, log.id, BY)
    assert rec.status.value == "undone" and sim.calls == []


def test_failed_undo_keeps_log_not_undone(db, sim):
    rec = make_rec(db, "i-sim-3", "stop_instance")
    log = execute(db, sim, rec.id, BY)
    sim.denied_actions.add("start_instance")
    undo(db, sim, log.id, BY)
    assert log.undone_at is None and "UnauthorizedOperation" in log.undo_info["undo_error"]
    assert rec.status.value == "done" and sim_state(sim, "i-sim-3").state == "stopped"
