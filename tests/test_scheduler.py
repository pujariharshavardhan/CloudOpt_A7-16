"""T5.6: scheduler jobs, service layer and the demo command (AC-5.7, AC-0.5)."""
import datetime as dt

import pytest
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import func, select

from cloudopt.config import get_config, load_config
from cloudopt.scheduler import build_scheduler, daily_job, parse_hhmm
from conftest import needs_data
from db.models import CostHistory, Prediction, Resource, ResourceType

ALIGNED = dt.date(2026, 11, 15)


def test_jobs_registered_with_configured_intervals():
    cfg = get_config()
    sched = build_scheduler(cfg)
    jobs = {j.id: j for j in sched.get_jobs()}
    assert set(jobs) == {"collect", "daily"}
    assert isinstance(jobs["collect"].trigger, IntervalTrigger)
    assert jobs["collect"].trigger.interval == dt.timedelta(minutes=cfg.schedule.collect_interval_minutes) \
        == dt.timedelta(hours=1)
    cron = jobs["daily"].trigger
    assert isinstance(cron, CronTrigger)
    fields = {f.name: str(f) for f in cron.fields}
    assert (fields["hour"], fields["minute"]) == ("0", "30")
    assert jobs["daily"].max_instances == 1


def test_schedule_follows_config_override():
    cfg = load_config(env={"CLOUDOPT_SCHEDULE__ANALYSE_TIME": "01:15",
                           "CLOUDOPT_SCHEDULE__COLLECT_INTERVAL_MINUTES": "30"})
    jobs = {j.id: j for j in build_scheduler(cfg).get_jobs()}
    assert jobs["collect"].trigger.interval == dt.timedelta(minutes=30)
    fields = {f.name: str(f) for f in jobs["daily"].trigger.fields}
    assert (fields["hour"], fields["minute"]) == ("1", "15")
    with pytest.raises(ValueError):
        parse_hhmm("25:00")


@pytest.fixture
def file_db(tmp_path, monkeypatch):
    """A SQLite file DB selected through CLOUDOPT_DB__URL, as the CLI would use it."""
    from engine import service
    monkeypatch.setenv("CLOUDOPT_DB__URL", f"sqlite:///{tmp_path / 'demo.db'}")
    get_config.cache_clear()
    service.reset_runtime()
    yield get_config()
    service.reset_runtime()
    get_config.cache_clear()


def counts(cfg):
    from engine import service
    with service.session() as s:
        return (s.scalar(select(func.count()).select_from(CostHistory)),
                s.scalars(select(Prediction)).all(),
                s.scalars(select(Resource)).all())


@needs_data
def test_demo_fast_forward(file_db, tmp_path, capsys):
    from cloudopt.__main__ import main
    main(["demo", "--fast-forward", "3", "--no-serve", "--start", ALIGNED.isoformat()])
    out = capsys.readouterr().out
    assert "simulated account starts 2026-11-15" in out
    # F24: money in the CLI output is in rupees (Indian grouping), stored values stay USD
    import re
    assert re.search(r"daily 2026-11-18: .* cost \u20b9\d{1,2}(,\d\d)*,\d{3}\.\d\d/month, waste \u20b9", out)
    assert '"currency": "INR"' in out and "$" not in out
    n_cost, preds, res = counts(file_db)
    # one cost_history row for the start day + one per fast-forwarded day
    assert n_cost == 4
    running = {r.id for r in res if r.type == ResourceType.EC2 and r.state == "running"}
    for day in [ALIGNED + dt.timedelta(days=k) for k in range(4)]:
        assert running <= {p.resource_id for p in preds if p.run_date == day}
    assert (tmp_path / "demo.sim.json").exists()

    # a new process (fresh runtime) continues the same simulated account from the state file
    from engine import service
    service.reset_runtime()
    assert service.get_runtime().now() == dt.datetime(2026, 11, 18)
    assert service.run_collect()["new_metrics"] == 0


@needs_data
def test_service_round_trip_and_scheduler_daily_job(file_db):
    from engine import service
    from db.init import init_db
    init_db(file_db.db.url)
    service.configure(file_db, start=ALIGNED, fresh=True)
    service.run_collect()
    d = service.run_daily()
    assert d["run_date"] == "2026-11-15" and sum(d["predicted_state_counts"].values()) == 16
    stops = [r for r in _open(service) if r["action"] == "stop_instance"]
    assert stops, "the fixture has confidently idle instances"
    rec = stops[0]
    assert service.execute(rec["id"], "Ram") == {"ok": False, "code": "not_approved",
                                                 "message": f"recommendation {rec['id']} is open, not approved"}
    a = service.approve(rec["id"], "Ram")
    assert a["ok"] and a["recommendation"]["status"] == "approved"
    x = service.execute(rec["id"], "Ram")
    assert x["ok"] and x["recommendation"]["status"] == "done" and x["action"]["result"] == "success"
    assert x["action"]["previous_state"]["state"] == "running"
    u = service.undo(x["action"]["id"], "Ram")
    assert u["ok"] and u["action"]["undone_by"] == "Ram"
    eip = next(r for r in _open(service) if r["action"] == "release_address")
    service.approve(eip["id"], "Ram")
    xe = service.execute(eip["id"], "Ram")
    assert xe["ok"] and service.undo(xe["action"]["id"], "Ram")["code"] == "unsupported"
    assert service.reject(999, "Ram")["code"] == "not_found"

    # the scheduler's daily job advances the simulated clock one day and analyses it
    out = daily_job(file_db)
    assert out["run_date"] == "2026-11-16" and out["collect"]["new_metrics"] > 0


def _open(service):
    from db.models import Recommendation, RecommendationStatus
    with service.session() as s:
        return [service.recommendation_dict(r) for r in s.scalars(
            select(Recommendation).where(Recommendation.status == RecommendationStatus.OPEN))]


def test_serve_without_api_says_so(capsys, monkeypatch):
    import cloudopt.__main__ as cli
    monkeypatch.setattr(cli, "api_available", lambda: False)
    cli.serve("127.0.0.1", 8000)
    assert "not built yet" in capsys.readouterr().out


def test_cli_display_cost_formats_rupees_and_switches_to_usd():
    from cloudopt.__main__ import display_cost, money_line
    from cloudopt.money import DisplayMoney
    row = {"day": "2026-11-18", "total_cost": 1787.338, "waste_cost": 871.63, "potential_saving": 74.98,
           "realised_saving": 0.0}
    inr = display_cost(row, DisplayMoney("INR", 88.0))
    assert inr == {"day": "2026-11-18", "total_cost": "\u20b91,57,285.74", "waste_cost": "\u20b976,703.44",
                   "potential_saving": "\u20b96,598.24", "realised_saving": "\u20b90.00", "currency": "INR",
                   "usd_to_inr": 88.0}
    usd = display_cost(row, DisplayMoney("USD", 88.0))
    assert usd["total_cost"] == "$1,787.34" and usd["currency"] == "USD"
    assert money_line(row, DisplayMoney("INR", 88.0)) == "cost \u20b91,57,285.74/month, waste \u20b976,703.44"
