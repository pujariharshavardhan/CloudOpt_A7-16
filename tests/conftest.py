"""Shared fixtures for the Phase 5 platform tests: a fresh in-memory SQLite DB and a
simulated adapter with a fixed start day (14 days of history visible on START)."""
import datetime as dt

import pytest

START = dt.date(2026, 11, 19)
DAY = dt.timedelta(days=1)


def _has_data() -> bool:
    from ml.data import bitbrains_dir
    return (bitbrains_dir() / "201309" / "1.csv").exists()


needs_data = pytest.mark.skipif(not _has_data(), reason="Bitbrains data not downloaded")


@pytest.fixture
def db_engine():
    from db.init import init_db
    from db.session import make_engine
    e = init_db(engine=make_engine("sqlite://"))
    yield e
    e.dispose()


@pytest.fixture
def session(db_engine):
    from db.session import get_sessionmaker
    s = get_sessionmaker(db_engine)()
    yield s
    s.close()


@pytest.fixture
def sim():
    from cloudopt.aws.simulated import SimulatedAdapter
    return SimulatedAdapter(start=START)


@pytest.fixture(scope="session")
def bundle():
    from engine.model import load_bundle
    return load_bundle()
