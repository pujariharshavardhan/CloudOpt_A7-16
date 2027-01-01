"""Executor and undo (AC-5.6, Guide A7, §9.7, O7).

    from engine.execute import approve, reject, execute, undo, ActionError
    approve(session, rec_id, by="Ram")
    log = execute(session, adapter, rec_id, executed_by="Ram")     # -> ActionLog
    undo(session, adapter, log.id, undone_by="Ram")

Safety rules
* only a recommendation in status ``approved`` is executed (``ActionError('not_approved')``);
  ``monitor`` is never executable; a protected resource is refused (``'protected'``) -- in
  all three cases nothing is called and nothing is written;
* every adapter call is made with ``dry_run=True`` first and only then for real; if the
  first dry run fails no real call is made (result ``dry_run_failed``);
* ``snapshot_delete`` deletes the volume only after its snapshot reports ``completed``;
* a multi-step action that fails half-way is rolled back where possible (rightsize:
  the stopped instance is started again on its old type).

Actions
    stop_instance       stop
    rightsize           stop (if running) -> modify_instance_type(target) -> start (if it was running)
    snapshot_delete     create_snapshot -> wait for completion -> delete_volume
    release_address     release_address
    schedule_shutdown   store the nightly schedule (stop 20:00, start 08:00, Mon-Fri, UTC) in
                        ``undo_info`` and stop now when outside office hours (A6: a real cron /
                        EventBridge rule is future work)

Every execution writes one ``actions_log`` row (``previous_state``, ``result`` = success |
failed | dry_run_failed, ``message``, ``undo_info`` with the steps taken) and moves the
recommendation to ``done`` or ``failed`` with ``executed_at`` (the platform clock), which
``engine.cost.realised_saving`` pro-rates from. The ``resources`` row is updated at once
so the dashboard does not wait for the next collection.

``undo(action_id)``: stop -> start; rightsize -> back to the previous type (and running);
snapshot_delete -> a new volume restored from the snapshot; schedule_shutdown -> schedule
removed and the instance started if it was stopped; release_address -> unsupported (AWS
cannot give a released address back). A successful undo sets ``undone_at/undone_by`` on
the log and the recommendation to ``undone``.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from cloudopt.aws.base import CloudAdapter
from cloudopt.aws.types import ActionResult
from cloudopt.clock import now_of
from db.models import (ActionLog, ActionType, Recommendation, RecommendationStatus, Resource, ResourceType)

OFFICE_START, OFFICE_END = 8, 20
SCHEDULE = {"stop_at": f"{OFFICE_END:02d}:00", "start_at": f"{OFFICE_START:02d}:00", "days": "Mon-Fri",
            "timezone": "UTC"}


class ActionError(Exception):
    """Refusal or impossible request; nothing was changed. ``code`` is machine-readable:
    not_found | not_approved | not_executable | protected | invalid_status |
    already_undone | not_undoable | unsupported."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class StepFailed(Exception):
    def __init__(self, step: str, result: ActionResult):
        super().__init__(f"{step} failed{' (dry run)' if result.dry_run else ''}: "
                         f"{result.error_code}: {result.message}")
        self.step, self.result = step, result


def _v(x):
    return None if x is None else getattr(x, "value", x)


def in_office_hours(t: dt.datetime) -> bool:
    return t.weekday() < 5 and OFFICE_START <= t.hour < OFFICE_END


class _Runner:
    """Runs adapter calls dry-run-first and records every call."""

    def __init__(self, adapter: CloudAdapter):
        self.adapter = adapter
        self.steps: list[dict[str, Any]] = []
        self.real_calls = 0

    def _rec(self, name: str, r: ActionResult) -> None:
        self.steps.append({"step": name, "dry_run": r.dry_run, "ok": r.ok, "error_code": r.error_code,
                           "message": r.message, "details": {k: v for k, v in r.details.items()}})

    def __call__(self, name: str, fn: Callable[..., ActionResult], *args) -> ActionResult:
        dry = fn(*args, dry_run=True)
        self._rec(name, dry)
        if not dry.ok:
            raise StepFailed(name, dry)
        real = fn(*args, dry_run=False)
        self.real_calls += 1
        self._rec(name, real)
        if not real.ok:
            raise StepFailed(name, real)
        return real


# ============================================================================ approval

def _get_rec(session: Session, rec_id: int) -> Recommendation:
    rec = session.get(Recommendation, rec_id)
    if rec is None:
        raise ActionError("not_found", f"recommendation {rec_id} does not exist")
    return rec


def approve(session: Session, rec_id: int, by: str, now: dt.datetime | None = None) -> Recommendation:
    """open | failed -> approved (monitor and protected resources cannot be approved)."""
    rec = _get_rec(session, rec_id)
    if rec.action == ActionType.MONITOR:
        raise ActionError("not_executable", "a 'monitor' recommendation has no action to approve")
    res = session.get(Resource, rec.resource_id)
    if res is not None and res.protected:
        raise ActionError("protected", f"{rec.resource_id} carries the protected tag")
    if rec.status not in (RecommendationStatus.OPEN, RecommendationStatus.FAILED):
        raise ActionError("invalid_status", f"cannot approve a recommendation in status {_v(rec.status)}")
    rec.status, rec.decided_by, rec.decided_at = RecommendationStatus.APPROVED, by, now or now_of()
    session.flush()
    return rec


def reject(session: Session, rec_id: int, by: str, now: dt.datetime | None = None) -> Recommendation:
    """open | approved -> rejected."""
    rec = _get_rec(session, rec_id)
    if rec.status not in (RecommendationStatus.OPEN, RecommendationStatus.APPROVED):
        raise ActionError("invalid_status", f"cannot reject a recommendation in status {_v(rec.status)}")
    rec.status, rec.decided_by, rec.decided_at = RecommendationStatus.REJECTED, by, now or now_of()
    session.flush()
    return rec


# ============================================================================ execute

def _snapshot_of(r: Resource) -> dict[str, Any]:
    return {"type": _v(r.type), "state": r.state, "instance_type": r.instance_type,
            "hourly_price": r.hourly_price, "size_gb": r.size_gb, "availability_zone": r.availability_zone,
            "public_ip": r.public_ip}


def _do_stop(run: _Runner, a: CloudAdapter, r: Resource, rec: Recommendation, now) -> dict:
    run("stop_instance", a.stop_instance, r.id)
    r.state = "stopped"
    return {"undo": "start_instance", "supported": True}


def _do_rightsize(run: _Runner, a: CloudAdapter, r: Resource, rec: Recommendation, now) -> dict:
    target, prev, was_running = rec.target_instance_type, r.instance_type, r.state == "running"
    if not target:
        raise ActionError("not_executable", "rightsize recommendation has no target type")
    stopped = False
    try:
        if was_running:
            run("stop_instance", a.stop_instance, r.id)
            stopped = True
        run("modify_instance_type", a.modify_instance_type, r.id, target)
        if was_running:
            run("start_instance", a.start_instance, r.id)
    except StepFailed:
        if any(s["step"] == "modify_instance_type" and not s["dry_run"] and s["ok"] for s in run.steps):
            r.instance_type = target                                    # type did change before the failure
            r.state = "stopped"
        elif stopped and run.steps[-1]["step"] != "start_instance":     # roll back: running on the old type
            rb = a.start_instance(r.id, dry_run=False)
            run._rec("rollback:start_instance", rb)
            r.state = "running" if rb.ok else "stopped"
        raise
    r.instance_type, r.state = target, "running" if was_running else r.state
    price = a.hourly_price(target)
    r.hourly_price = price if price is not None else r.hourly_price
    return {"undo": "rightsize_back", "supported": True, "previous_type": prev, "new_type": target,
            "was_running": was_running}


def _do_snapshot_delete(run: _Runner, a: CloudAdapter, r: Resource, rec: Recommendation, now) -> dict:
    snap = run("create_snapshot", a.create_snapshot, r.id)
    snap_id, state = snap.details.get("snapshot_id"), snap.details.get("state")
    if not snap_id or state != "completed":            # Boto3Adapter waits for completion itself
        raise StepFailed("wait_snapshot", ActionResult("create_snapshot", r.id, False, ok=False,
                                                       error_code="SnapshotNotCompleted",
                                                       message=f"snapshot {snap_id} state {state}; volume kept"))
    run("delete_volume", a.delete_volume, r.id)
    r.state = "deleted"
    return {"undo": "create_volume_from_snapshot", "supported": True, "snapshot_id": snap_id,
            "volume_id": r.id, "availability_zone": r.availability_zone, "volume_type": r.instance_type,
            "size_gb": r.size_gb}


def _do_release(run: _Runner, a: CloudAdapter, r: Resource, rec: Recommendation, now) -> dict:
    run("release_address", a.release_address, r.id)
    r.state = "released"
    return {"undo": None, "supported": False, "public_ip": r.public_ip,
            "note": "a released Elastic IP cannot be re-allocated with the same address"}


def _do_schedule(run: _Runner, a: CloudAdapter, r: Resource, rec: Recommendation, now) -> dict:
    stopped_now = False
    if not in_office_hours(now) and r.state == "running":
        run("stop_instance", a.stop_instance, r.id)
        r.state, stopped_now = "stopped", True
    return {"undo": "remove_schedule", "supported": True, "schedule": dict(SCHEDULE), "stopped_now": stopped_now}


ACTIONS = {ActionType.STOP_INSTANCE: _do_stop, ActionType.RIGHTSIZE: _do_rightsize,
           ActionType.SNAPSHOT_DELETE: _do_snapshot_delete, ActionType.RELEASE_ADDRESS: _do_release,
           ActionType.SCHEDULE_SHUTDOWN: _do_schedule}


def execute(session: Session, adapter: CloudAdapter, recommendation_id: int, executed_by: str,
            now: dt.datetime | None = None) -> ActionLog:
    """Execute an approved recommendation; returns the ``actions_log`` row (see module doc)."""
    rec = _get_rec(session, recommendation_id)
    if rec.status != RecommendationStatus.APPROVED:
        raise ActionError("not_approved", f"recommendation {rec.id} is {_v(rec.status)}, not approved")
    fn = ACTIONS.get(ActionType(_v(rec.action)))
    if fn is None:
        raise ActionError("not_executable", f"'{_v(rec.action)}' is not an executable action")
    r = session.get(Resource, rec.resource_id)
    if r is None:
        raise ActionError("not_found", f"resource {rec.resource_id} does not exist")
    if r.protected:
        raise ActionError("protected", f"{r.id} carries the protected tag; refusing to act")

    now = now or now_of(adapter)
    previous = _snapshot_of(r)
    run = _Runner(adapter)
    try:
        undo_info = fn(run, adapter, r, rec, now)
        result, message = "success", f"{_v(rec.action)} done"
        rec.status = RecommendationStatus.DONE
    except StepFailed as e:
        undo_info = None
        result = "dry_run_failed" if run.real_calls == 0 else "failed"
        message = str(e)
        rec.status = RecommendationStatus.FAILED
    rec.executed_at = now
    log = ActionLog(recommendation_id=rec.id, resource_id=r.id, action=_v(rec.action), executed_by=executed_by,
                    executed_at=now, dry_run_ok=all(s["ok"] for s in run.steps if s["dry_run"]),
                    previous_state=previous, result=result, message=message,
                    undo_info={**(undo_info or {}), "steps": run.steps,
                               "est_monthly_saving": rec.est_monthly_saving})
    session.add(log)
    session.flush()
    return log


# ============================================================================ undo

def undo(session: Session, adapter: CloudAdapter, action_id: int, undone_by: str,
         now: dt.datetime | None = None) -> ActionLog:
    """Reverse a successful action (see module doc). Raises ``ActionError`` when the action
    cannot be undone; a failing undo leaves the log not-undone with ``undo_error`` set."""
    log = session.get(ActionLog, action_id)
    if log is None:
        raise ActionError("not_found", f"action {action_id} does not exist")
    if log.undone_at is not None:
        raise ActionError("already_undone", f"action {action_id} was undone at {log.undone_at}")
    if log.result != "success":
        raise ActionError("not_undoable", f"action {action_id} did not succeed ({log.result})")
    info = dict(log.undo_info or {})
    if not info.get("supported", False):
        raise ActionError("unsupported", f"undo of {log.action} is not supported: {info.get('note', '')}".strip())

    now = now or now_of(adapter)
    run = _Runner(adapter)
    r = session.get(Resource, log.resource_id)
    prev = log.previous_state or {}
    new_volume = None
    try:
        if log.action == "stop_instance":
            run("start_instance", adapter.start_instance, log.resource_id)
            r.state = "running"
        elif log.action == "schedule_shutdown":
            if info.get("stopped_now") and r.state == "stopped":
                run("start_instance", adapter.start_instance, log.resource_id)
                r.state = "running"
        elif log.action == "rightsize":
            if r.state == "running":
                run("stop_instance", adapter.stop_instance, log.resource_id)
                r.state = "stopped"
            run("modify_instance_type", adapter.modify_instance_type, log.resource_id, info["previous_type"])
            r.instance_type, r.hourly_price = info["previous_type"], prev.get("hourly_price", r.hourly_price)
            if info.get("was_running"):
                run("start_instance", adapter.start_instance, log.resource_id)
                r.state = "running"
        elif log.action == "snapshot_delete":
            res = run("create_volume_from_snapshot", adapter.create_volume_from_snapshot, info["snapshot_id"],
                      info.get("availability_zone"), info.get("volume_type"))
            new_volume = res.details["volume_id"]
            if session.get(Resource, new_volume) is None:
                session.add(Resource(
                    id=new_volume, type=ResourceType.EBS, name=f"restored-{log.resource_id}",
                    instance_type=info.get("volume_type"), size_gb=info.get("size_gb"), state="available",
                    launch_time=now, region=r.region if r else None,
                    availability_zone=info.get("availability_zone"),
                    tags={"cloudopt:restored-from": info["snapshot_id"]},
                    gb_month_price=r.gb_month_price if r else None))
        else:
            raise ActionError("unsupported", f"no undo for {log.action}")
    except StepFailed as e:
        log.undo_info = {**info, "undo_error": str(e), "undo_steps": run.steps}
        session.flush()
        return log

    log.undone_at, log.undone_by = now, undone_by
    log.undo_info = {**info, "undo_steps": run.steps, **({"restored_volume_id": new_volume} if new_volume else {})}
    rec = session.get(Recommendation, log.recommendation_id) if log.recommendation_id else None
    if rec is not None:
        rec.status = RecommendationStatus.UNDONE
    session.flush()
    return log


def log_dict(log: ActionLog) -> dict[str, Any]:
    """JSON-able view of an ``actions_log`` row (API / service layer)."""
    return {"id": log.id, "recommendation_id": log.recommendation_id, "resource_id": log.resource_id,
            "action": log.action, "executed_by": log.executed_by,
            "executed_at": log.executed_at.isoformat() if log.executed_at else None,
            "dry_run_ok": log.dry_run_ok, "previous_state": log.previous_state, "result": log.result,
            "message": log.message, "undo_info": log.undo_info,
            "undo_supported": bool((log.undo_info or {}).get("supported")) and log.result == "success",
            "undone_at": log.undone_at.isoformat() if log.undone_at else None, "undone_by": log.undone_by}
