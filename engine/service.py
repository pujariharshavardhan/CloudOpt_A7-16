"""Service layer: what the CLI, the scheduler and the FastAPI app (Phase 6) call.

Every function opens its own session (commit on success), uses the process-wide
``Runtime`` (DB engine + adapter + model bundle) and returns plain JSON-able dicts.

    from engine import service
    service.run_collect()                 # inventory + new metrics
    service.run_daily()                   # analyse + cost + recommend for today
    service.approve(rec_id, by="Ram"); service.execute(rec_id, by="Ram"); service.undo(action_id, by="Ram")

Runtime
    ``get_runtime(cfg)`` builds it once per (DB URL, adapter mode). In simulated mode the
    adapter's state (virtual clock, stopped instances, deleted volumes, snapshots) is
    saved after every job to ``<db file>.sim.json`` next to a SQLite file DB, so
    ``python -m cloudopt serve`` continues the account that ``demo`` fast-forwarded.
    ``configure(...)`` installs an explicit runtime (tests, demo); ``reset_runtime()`` drops it.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import Engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from cloudopt.aws import CloudAdapter, get_adapter
from cloudopt.clock import now_of
from cloudopt.config import Config, get_config
from db.session import get_engine, session_scope

_lock = threading.RLock()            # jobs, approvals and executions never interleave
_runtime: Optional["Runtime"] = None


# ============================================================================ runtime

def sim_state_path(cfg: Config) -> Path | None:
    """Where the simulated account is persisted: next to a SQLite file DB, else None."""
    u = make_url(cfg.db.url)
    if u.get_backend_name() == "sqlite":
        if u.database in (None, "", ":memory:"):
            return None
        p = Path(u.database)
        return p.with_name(p.stem + ".sim.json")
    return Path.cwd() / "cloudopt.sim.json"


@dataclass
class Runtime:
    cfg: Config
    engine: Engine
    adapter: CloudAdapter
    bundle_obj: Any = None                    # engine.model.ModelBundle, loaded lazily
    state_path: Path | None = None
    last_runs: dict[str, str] = field(default_factory=dict)

    @property
    def simulated(self) -> bool:
        return hasattr(self.adapter, "export_state")

    def bundle(self):
        if self.bundle_obj is None:
            from engine.model import load_bundle
            self.bundle_obj = load_bundle()
        return self.bundle_obj

    def save_state(self) -> None:
        if self.simulated and self.state_path is not None:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(self.adapter.export_state(), indent=1))

    def now(self) -> dt.datetime:
        return now_of(self.adapter)


def make_adapter(cfg: Config, start: dt.date | None = None, fresh: bool = False) -> CloudAdapter:
    """The configured adapter; a simulated one resumes from its state file unless ``fresh``.
    A new simulated account starts on ``start`` or, by default, on ``aligned_start()`` (the
    latest week-aligned day <= today, so trace weekdays are preserved)."""
    path = sim_state_path(cfg)
    if cfg.aws.adapter == "simulated" and not fresh and path is not None and path.exists():
        from cloudopt.aws.simulated import SimulatedAdapter
        tag = (cfg.aws.protected_tag.key, cfg.aws.protected_tag.value)
        return SimulatedAdapter.from_state(json.loads(path.read_text()), region=cfg.aws.region,
                                           protected_tag=tag)
    if cfg.aws.adapter == "simulated":
        from cloudopt.aws.simulated import aligned_start
        return get_adapter(cfg, start=start or aligned_start())
    return get_adapter(cfg)


def configure(cfg: Config | None = None, adapter: CloudAdapter | None = None, bundle=None,
              engine: Engine | None = None, start: dt.date | None = None,
              fresh: bool = False, persist: bool = True) -> Runtime:
    """Install the process runtime explicitly (tests, the demo). ``fresh`` ignores a saved
    simulated state; ``persist=False`` never writes one."""
    global _runtime
    cfg = cfg or get_config()
    with _lock:
        _runtime = Runtime(cfg=cfg, engine=engine or get_engine(cfg.db.url),
                           adapter=adapter or make_adapter(cfg, start=start, fresh=fresh),
                           bundle_obj=bundle, state_path=sim_state_path(cfg) if persist else None)
        return _runtime


def get_runtime(cfg: Config | None = None) -> Runtime:
    cfg = cfg or (_runtime.cfg if _runtime else get_config())
    with _lock:
        if _runtime is None or _runtime.cfg.db.url != cfg.db.url or _runtime.cfg.aws.adapter != cfg.aws.adapter:
            configure(cfg)
        return _runtime


def reset_runtime() -> None:
    global _runtime
    with _lock:
        _runtime = None


def session(rt: Runtime | None = None):
    """``with service.session() as s:`` -- a committed-on-success session on the runtime DB."""
    return session_scope((rt or get_runtime()).engine)


# ============================================================================ jobs

def run_collect(cfg: Config | None = None) -> dict[str, Any]:
    """Collection job (hourly): inventory + new metrics."""
    from collector.collect import run as collect
    rt = get_runtime(cfg)
    with _lock, session(rt) as s:
        out = collect(rt.adapter, s, rt.cfg)
    rt.save_state()
    rt.last_runs["collect"] = out["collected_at"]
    return out


def run_daily(cfg: Config | None = None, as_of: dt.date | None = None, advance_days: int = 0,
              collect: bool = False) -> dict[str, Any]:
    """Daily job: analysis -> recommendations -> cost_history for ``as_of`` (default: today
    on the platform clock). ``advance_days`` moves the simulated clock first (the scheduler's
    daily job and ``demo --fast-forward`` use 1); ``collect=True`` runs a collection before
    the analysis. On a real adapter ``advance_days`` must be 0."""
    from engine import analyse, cost, recommend
    rt = get_runtime(cfg)
    with _lock:
        if advance_days:
            if not rt.simulated:
                raise ValueError("advance_days needs the simulated adapter")
            rt.adapter.advance(advance_days)
        collected = run_collect(rt.cfg) if collect else None
        as_of = as_of or rt.now().date()
        bundle = rt.bundle()
        with session(rt) as s:
            res = analyse.run(s, bundle, as_of, rt.cfg)
            recs = recommend.run(s, as_of, adapter=rt.adapter, tau=bundle.tau, cfg=rt.cfg)
            costs = cost.run(s, as_of, rt.cfg)
        rt.save_state()
    summary = res.summary()
    rt.last_runs["analyse"] = rt.now().isoformat()
    out = {"run_date": as_of.isoformat(), "clock": rt.now().isoformat(),
           "predicted_state_counts": summary["predicted_state_counts"],
           "predictions": summary["predictions"], "recommendations": recs, "cost": costs}
    if collected is not None:
        out["collect"] = {k: v for k, v in collected.items() if k != "new_metrics_per_resource"}
    return out


run_analyse = run_daily          # `python -m cloudopt analyse` / POST /jobs/analyse


# ============================================================================ decisions

def _error(e) -> dict[str, Any]:
    return {"ok": False, "code": e.code, "message": e.message}


def recommendation_dict(rec) -> dict[str, Any]:
    v = lambda x: None if x is None else getattr(x, "value", x)  # noqa: E731
    iso = lambda t: None if t is None else t.isoformat()  # noqa: E731
    return {"id": rec.id, "resource_id": rec.resource_id, "prediction_id": rec.prediction_id,
            "action": v(rec.action), "target_instance_type": rec.target_instance_type,
            "est_monthly_saving": rec.est_monthly_saving, "confidence": rec.confidence, "risk": v(rec.risk),
            "status": v(rec.status), "reason": rec.reason, "decided_by": rec.decided_by,
            "decided_at": iso(rec.decided_at), "executed_at": iso(rec.executed_at),
            "created_at": iso(rec.created_at), "updated_at": iso(rec.updated_at)}


def approve(rec_id: int, by: str, cfg: Config | None = None) -> dict[str, Any]:
    """open | failed -> approved. ``{"ok": True, "recommendation": {...}}`` or
    ``{"ok": False, "code": ..., "message": ...}``."""
    from engine.execute import ActionError, approve as _approve
    rt = get_runtime(cfg)
    try:
        with _lock, session(rt) as s:
            return {"ok": True, "recommendation": recommendation_dict(_approve(s, rec_id, by, now=rt.now()))}
    except ActionError as e:
        return _error(e)


def reject(rec_id: int, by: str, cfg: Config | None = None) -> dict[str, Any]:
    """open | approved -> rejected."""
    from engine.execute import ActionError, reject as _reject
    rt = get_runtime(cfg)
    try:
        with _lock, session(rt) as s:
            return {"ok": True, "recommendation": recommendation_dict(_reject(s, rec_id, by, now=rt.now()))}
    except ActionError as e:
        return _error(e)


def execute(rec_id: int, by: str, cfg: Config | None = None) -> dict[str, Any]:
    """Execute an approved recommendation. ``ok`` is True only when the action succeeded;
    a failed or dry-run-failed execution returns ``ok: False`` *with* the ``action`` log."""
    from engine.execute import ActionError, execute as _execute, log_dict
    rt = get_runtime(cfg)
    try:
        with _lock, session(rt) as s:
            from db.models import Recommendation
            log = _execute(s, rt.adapter, rec_id, by)
            rec = s.get(Recommendation, rec_id)
            out = {"ok": log.result == "success", "action": log_dict(log),
                   "recommendation": recommendation_dict(rec)}
            if not out["ok"]:
                out.update(code=log.result, message=log.message)
        rt.save_state()
        return out
    except ActionError as e:
        return _error(e)


def undo(action_id: int, by: str, cfg: Config | None = None) -> dict[str, Any]:
    """Undo an executed action; ``code == "unsupported"`` for a released Elastic IP."""
    from engine.execute import ActionError, log_dict, undo as _undo
    rt = get_runtime(cfg)
    try:
        with _lock, session(rt) as s:
            log = _undo(s, rt.adapter, action_id, by)
            out = {"ok": log.undone_at is not None, "action": log_dict(log)}
            if not out["ok"]:
                out.update(code="undo_failed", message=(log.undo_info or {}).get("undo_error", ""))
        rt.save_state()
        return out
    except ActionError as e:
        return _error(e)


# ============================================================================ read side

def describe_db(cfg: Config | None = None) -> dict[str, Any]:
    """Counts the demo prints (and a quick health view for the API)."""
    from collections import Counter

    from sqlalchemy import func, select

    from db.models import ActionLog, CostHistory, Metric, Prediction, Recommendation, Resource
    rt = get_runtime(cfg)
    v = lambda x: None if x is None else getattr(x, "value", x)  # noqa: E731
    with session(rt) as s:
        res = s.scalars(select(Resource)).all()
        last = s.scalar(select(func.max(Prediction.run_date)))
        preds_last = s.scalars(select(Prediction).where(Prediction.run_date == last)).all() if last else []
        recs = s.scalars(select(Recommendation)).all()
        ch = s.scalars(select(CostHistory).order_by(CostHistory.day)).all()
        return {
            "clock": rt.now().isoformat(),
            "resources": dict(Counter(f"{v(r.type)}:{r.state}" for r in res)),
            "protected": sorted(r.id for r in res if r.protected),
            "metrics_rows": s.scalar(select(func.count()).select_from(Metric)),
            "predictions_total": s.scalar(select(func.count()).select_from(Prediction)),
            "predictions_by_run_date": {str(d): n for d, n in s.execute(
                select(Prediction.run_date, func.count()).group_by(Prediction.run_date)).all()},
            "latest_run_date": str(last) if last else None,
            "latest_predicted_state": dict(Counter(v(p.predicted_state) for p in preds_last)),
            "latest_current_state": dict(Counter(str(v(p.current_state)) for p in preds_last)),
            "recommendations_by_action_status": dict(Counter(f"{v(r.action)}:{v(r.status)}" for r in recs)),
            "actions_log_rows": s.scalar(select(func.count()).select_from(ActionLog)),
            "cost_history": [{"day": str(c.day), "total_cost": round(c.total_cost, 2),
                              "waste_cost": round(c.waste_cost, 2), "potential_saving": round(c.potential_saving, 2),
                              "realised_saving": round(c.realised_saving, 2)} for c in ch],
        }
