"""Shared helpers of the API routes: runtime access, value coercion, error mapping."""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from fastapi.responses import JSONResponse

from engine import service

# service error code -> HTTP status (AC-6.1). Refusals that depend on the object's
# current state are conflicts (409); an action that ran and failed is 422.
ERROR_STATUS = {
    "not_found": 404,
    "not_approved": 409, "not_executable": 409, "protected": 409, "invalid_status": 409,
    "already_undone": 409, "not_undoable": 409, "unsupported": 409, "not_simulated": 409,
    "failed": 422, "dry_run_failed": 422, "undo_failed": 422,
}


def rt():
    return service.get_runtime()


def v(x) -> Optional[str]:
    return None if x is None else getattr(x, "value", x)


def iso(x) -> Optional[str]:
    if x is None:
        return None
    return x.isoformat() if isinstance(x, (dt.date, dt.datetime)) else str(x)


def rnd(x, n: int = 4) -> Optional[float]:
    return None if x is None else round(float(x), n)


def result_or_error(out: dict[str, Any]):
    """Pass a service ``{"ok": True, ...}`` through; turn ``ok: False`` into a JSON error
    with the mapped status (the body keeps every key, e.g. the failed action log)."""
    if out.get("ok"):
        return out
    return JSONResponse(status_code=ERROR_STATUS.get(out.get("code"), 409), content=out)


def error(code: str, message: str):
    return JSONResponse(status_code=ERROR_STATUS.get(code, 400),
                        content={"ok": False, "code": code, "message": message})
