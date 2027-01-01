"""On-demand jobs (AC-5.7, AC-6.1):

    POST /api/jobs/collect    one collection pass (inventory + new metrics)
    POST /api/jobs/analyse    analysis + recommendations + cost_history for today (platform clock)
    POST /api/jobs/advance    simulated mode only: move the virtual clock one day, collect, analyse
                              (the dashboard's "Advance 1 day" / fast-forward button); 409 otherwise

The ``result`` money (the day's cost row, the open recommendations' potential saving) is in the
display currency named by ``result.currency``, converted once in ``api/money.py`` (F24).
"""
from __future__ import annotations

from fastapi import APIRouter

from api import money
from api.deps import error, rt
from api.schemas import ErrorOut, JobOut
from engine import service

router = APIRouter(tags=["jobs"])


def _slim_daily(out: dict) -> dict:
    out = dict(out)
    out.pop("predictions", None)            # per-resource detail is available from /api/resources
    return money.job_result(money.current(), out)


@router.post("/jobs/collect", response_model=JobOut)
def collect():
    out = service.run_collect()
    out = {k: v for k, v in out.items() if k != "new_metrics_per_resource"}
    return {"job": "collect", "clock": rt().now().isoformat(), "result": out}


@router.post("/jobs/analyse", response_model=JobOut)
def analyse():
    return {"job": "analyse", "clock": rt().now().isoformat(), "result": _slim_daily(service.run_daily())}


@router.post("/jobs/advance", response_model=JobOut, responses={409: {"model": ErrorOut}})
def advance():
    if not rt().simulated:
        return error("not_simulated", "advancing the clock needs the simulated adapter")
    out = service.run_daily(advance_days=1, collect=True)
    return {"job": "advance", "clock": rt().now().isoformat(), "result": _slim_daily(out)}
