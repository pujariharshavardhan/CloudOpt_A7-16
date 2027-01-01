"""Recommendations and the action log:

    GET  /api/recommendations?status=open,approved&action=&include_monitor=true
    POST /api/recommendations/{id}/approve   {"by": "Ram"}
    POST /api/recommendations/{id}/reject    {"by": "Ram"}
    POST /api/recommendations/{id}/execute   {"by": "Ram"}
    GET  /api/actions
    POST /api/actions/{id}/undo              {"by": "Ram"}

Errors are ``{"ok": false, "code", "message"}`` with 404 (not_found), 409 (a refusal
that depends on current state: not_approved, not_executable, protected, invalid_status,
already_undone, not_undoable, unsupported) or 422 (the action ran and failed: failed,
dry_run_failed, undo_failed -- the body then also carries the ``action`` log).

Money (``est_monthly_saving``, and the price / saving an action log quotes) is in the display
currency named by ``currency`` (INR by default), converted once in ``api/money.py`` (F24).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Query
from sqlalchemy import select

from api import money
from api.deps import result_or_error, rt, v
from api.schemas import ActionOut, ByBody, DecisionOut, ErrorOut, ExecuteOut, RecommendationOut, UndoOut
from db.models import ActionLog, ActionType, Recommendation, Resource
from engine import service
from engine.execute import ACTIONS, log_dict

router = APIRouter(tags=["recommendations"])

EXECUTABLE = {a.value for a in ACTIONS}
ERRORS = {404: {"model": ErrorOut}, 409: {"model": ErrorOut}, 422: {"model": ErrorOut}}


def enrich(rec: dict, s) -> dict:
    """A service recommendation dict (USD) -> the API row (display currency, resource fields)."""
    r = s.get(Resource, rec["resource_id"])
    return money.recommendation(money.current(), {
        **rec, "executable": rec["action"] in EXECUTABLE,
        "resource_name": r.name if r else None, "resource_type": v(r.type) if r else None,
        "instance_type": r.instance_type if r else None, "protected": bool(r.protected) if r else False})


def _with_resource(out: dict) -> dict:
    if out.get("ok") and "recommendation" in out:
        with service.session(rt()) as s:
            out["recommendation"] = enrich(out["recommendation"], s)
        out.update(money.current().meta())
    return out


@router.get("/recommendations", response_model=list[RecommendationOut])
def list_recommendations(status: Optional[str] = Query(None, description="comma-separated: open, approved, "
                                                                         "rejected, done, failed, undone"),
                         action: Optional[str] = Query(None, description="comma-separated action types"),
                         include_monitor: bool = Query(True, description="false hides 'monitor' rows")):
    """Recommendations sorted by estimated monthly saving (highest first)."""
    statuses = {x.strip() for x in status.split(",")} if status else None
    actions = {x.strip() for x in action.split(",")} if action else None
    with service.session(rt()) as s:
        recs = s.scalars(select(Recommendation)).all()
        out = []
        for r in recs:
            d = service.recommendation_dict(r)
            if statuses and d["status"] not in statuses:
                continue
            if actions and d["action"] not in actions:
                continue
            if not include_monitor and r.action == ActionType.MONITOR:
                continue
            out.append(enrich(d, s))
    out.sort(key=lambda d: (-(d["est_monthly_saving"] or 0.0), d["id"]))
    return out


@router.post("/recommendations/{rec_id}/approve", response_model=DecisionOut, responses=ERRORS)
def approve(rec_id: int, body: ByBody = Body(default_factory=ByBody)):
    """open | failed -> approved."""
    return result_or_error(_with_resource(service.approve(rec_id, body.by)))


@router.post("/recommendations/{rec_id}/reject", response_model=DecisionOut, responses=ERRORS)
def reject(rec_id: int, body: ByBody = Body(default_factory=ByBody)):
    """open | approved -> rejected."""
    return result_or_error(_with_resource(service.reject(rec_id, body.by)))


@router.post("/recommendations/{rec_id}/execute", response_model=ExecuteOut, responses=ERRORS)
def execute(rec_id: int, body: ByBody = Body(default_factory=ByBody)):
    """Execute an approved recommendation (dry run first, then for real)."""
    out = service.execute(rec_id, body.by)
    m = money.current()
    if "recommendation" in out:
        with service.session(rt()) as s:
            out["recommendation"] = enrich(out["recommendation"], s)
    if "action" in out:
        out["action"] = money.action(m, out["action"])
    if "recommendation" in out or "action" in out:
        out.update(m.meta())
    return result_or_error(out)


def action_row(log: ActionLog, s) -> dict:
    d = log_dict(log)
    rec = s.get(Recommendation, log.recommendation_id) if log.recommendation_id else None
    d["approved_by"] = rec.decided_by if rec else None
    d["est_monthly_saving"] = rec.est_monthly_saving if rec else (log.undo_info or {}).get("est_monthly_saving")
    return money.action(money.current(), d)


@router.get("/actions", response_model=list[ActionOut])
def list_actions():
    """The action log, newest first, with who approved each action."""
    with service.session(rt()) as s:
        return [action_row(a, s) for a in s.scalars(select(ActionLog).order_by(ActionLog.id.desc()))]


@router.post("/actions/{action_id}/undo", response_model=UndoOut, responses=ERRORS)
def undo(action_id: int, body: ByBody = Body(default_factory=ByBody)):
    """Reverse an executed action (EIP release: 409 unsupported)."""
    out = service.undo(action_id, body.by)
    m = money.current()
    if out.get("ok"):
        with service.session(rt()) as s:
            out["action"] = action_row(s.get(ActionLog, action_id), s)
    elif "action" in out:
        out["action"] = money.action(m, out["action"])
    if "action" in out:
        out.update(m.meta())
    return result_or_error(out)
