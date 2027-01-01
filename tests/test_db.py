"""T4.1: schema on SQLite in-memory (AC-4.1)."""
import datetime as dt

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, StatementError

from db.init import init_db, main
from db.models import (TABLES, ActionLog, CostHistory, DailyFeature, Metric, Prediction,
                       Recommendation, RecommendationStatus, Resource, ResourceType, StateClass)
from db.session import get_sessionmaker, make_engine

TS = dt.datetime(2026, 11, 1, 0, 5)


@pytest.fixture
def engine():
    e = init_db(engine=make_engine("sqlite://"))
    yield e
    e.dispose()


@pytest.fixture
def session(engine):
    s = get_sessionmaker(engine)()
    s.add(Resource(id="i-1", type=ResourceType.EC2, instance_type="t3.large", vcpu=2, memory_gb=8,
                   state="running", tags={"Environment": "development"}, hourly_price=0.0832))
    s.commit()
    yield s
    s.close()


def test_seven_tables_created(engine):
    assert set(TABLES) <= set(inspect(engine).get_table_names())
    assert len(TABLES) == 7


def test_init_is_idempotent(engine):
    init_db(engine=engine)
    init_db(engine=engine)
    assert set(TABLES) <= set(inspect(engine).get_table_names())


def test_resource_roundtrip_json_tags(session):
    r = session.get(Resource, "i-1")
    assert r.tags == {"Environment": "development"} and r.type is ResourceType.EC2
    assert isinstance(r.first_seen, dt.datetime)


def test_duplicate_metric_rejected(session):
    session.add(Metric(resource_id="i-1", timestamp=TS, cpu_avg=1.0, cpu_max=2.0, mem_pct=None,
                       net_kbps=0.5, disk_kbps=3.0))
    session.commit()
    session.add(Metric(resource_id="i-1", timestamp=TS, cpu_avg=9.0))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert session.query(Metric).count() == 1
    assert session.query(Metric).one().mem_pct is None      # AC-4.5: NULL memory allowed


def test_duplicate_daily_feature_rejected(session):
    session.add(DailyFeature(resource_id="i-1", day=dt.date(2026, 11, 1), n_samples=288))
    session.commit()
    session.add(DailyFeature(resource_id="i-1", day=dt.date(2026, 11, 1), n_samples=10))
    with pytest.raises(IntegrityError):
        session.commit()


def test_foreign_keys_enforced(session):
    session.add(Metric(resource_id="i-missing", timestamp=TS, cpu_avg=1.0))
    with pytest.raises(IntegrityError):
        session.commit()


def test_status_enum_accepts_all_and_rejects_unknown(session, engine):
    for st in ["open", "approved", "rejected", "done", "failed", "undone"]:
        session.add(Recommendation(resource_id="i-1", action="monitor", status=st))
    session.commit()
    assert {r.status for r in session.query(Recommendation)} == set(RecommendationStatus)

    session.add(Recommendation(resource_id="i-1", action="monitor", status="bogus"))
    with pytest.raises(StatementError):
        session.commit()
    session.rollback()
    # Also enforced in the database itself (CHECK constraint), not only by SQLAlchemy.
    with engine.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("INSERT INTO recommendations (resource_id, action, est_monthly_saving, status, "
                       "created_at, updated_at) VALUES ('i-1', 'monitor', 0, 'bogus', "
                       "'2026-11-01', '2026-11-01')"))


def test_default_status_open(session):
    rec = Recommendation(resource_id="i-1", action="stop_instance", est_monthly_saving=60.7, confidence=0.91,
                         risk="medium")
    session.add(rec)
    session.commit()
    assert rec.status is RecommendationStatus.OPEN


def test_prediction_unique_per_run_date_and_other_tables(session):
    d = dt.date(2026, 11, 2)
    session.add(Prediction(resource_id="i-1", run_date=d, current_state="idle",
                           predicted_state=StateClass.COLLECTING, confidence=None))
    session.add(ActionLog(resource_id="i-1", action="stop_instance", executed_by="Ram", result="success",
                          previous_state={"state": "running"}, undo_info={"start": True}))
    session.add(CostHistory(day=d, total_cost=100.0, waste_cost=40.0, realised_saving=0.0))
    session.commit()
    session.add(Prediction(resource_id="i-1", run_date=d, predicted_state="idle", confidence=0.9))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    log = session.query(ActionLog).one()
    assert log.previous_state == {"state": "running"} and isinstance(log.executed_at, dt.datetime)


def test_cli_creates_file_db(tmp_path, capsys):
    url = f"sqlite:///{tmp_path / 'c.db'}"
    main(["--url", url])
    assert "recommendations" in capsys.readouterr().out
    assert (tmp_path / "c.db").exists()
