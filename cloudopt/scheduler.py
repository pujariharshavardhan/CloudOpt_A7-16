"""Job scheduler (AC-5.7): collection every ``schedule.collect_interval_minutes`` (60) and the
daily job (analysis + recommendations + cost) at ``schedule.analyse_time`` (00:30 UTC).

    python -m cloudopt scheduler          # blocking, Ctrl+C to stop
    from cloudopt.scheduler import build_scheduler, collect_job, daily_job

Both jobs are plain functions, so the API (``POST /jobs/collect``, ``/jobs/analyse``) and
the CLI can run them on demand. In simulated mode the daily job first advances the
virtual clock one day and collects that day, so a running scheduler (or the demo's
``--fast-forward``) moves the simulated account forward one day per analysis run; the
hourly collection then finds nothing new, which is harmless.
"""
from __future__ import annotations

from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import BaseScheduler
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from cloudopt.config import Config, get_config


def parse_hhmm(s: str) -> tuple[int, int]:
    h, m = (int(x) for x in str(s).split(":"))
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"bad time {s!r}, expected HH:MM")
    return h, m


def collect_job(cfg: Config | None = None) -> dict[str, Any]:
    from engine import service
    return service.run_collect(cfg)


def daily_job(cfg: Config | None = None) -> dict[str, Any]:
    from engine import service
    cfg = cfg or get_config()
    if cfg.aws.adapter == "simulated":
        return service.run_daily(cfg, advance_days=1, collect=True)
    return service.run_daily(cfg)


def build_scheduler(cfg: Config | None = None, blocking: bool = False) -> BaseScheduler:
    """A configured (not started) APScheduler with the jobs ``collect`` and ``daily``."""
    cfg = cfg or get_config()
    sched = (BlockingScheduler if blocking else BackgroundScheduler)(timezone="UTC")
    common = {"max_instances": 1, "coalesce": True, "replace_existing": True, "kwargs": {"cfg": cfg}}
    sched.add_job(collect_job, IntervalTrigger(minutes=cfg.schedule.collect_interval_minutes, timezone="UTC"),
                  id="collect", name="hourly collection", **common)
    h, m = parse_hhmm(cfg.schedule.analyse_time)
    sched.add_job(daily_job, CronTrigger(hour=h, minute=m, timezone="UTC"),
                  id="daily", name="daily analysis + recommendations + cost", **common)
    return sched
