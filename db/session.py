"""Engine and session factory from ``config.db.url`` (AC-4.1, F17).

    from db.session import session_scope
    with session_scope() as s:
        s.add(...)

SQLite (default ``sqlite:///cloudopt.db``, relative to the working directory) gets
``check_same_thread=False`` (FastAPI / APScheduler use threads) and
``PRAGMA foreign_keys=ON`` on every connection; an in-memory URL uses a
``StaticPool`` so every session sees the same database. PostgreSQL is a URL
change only, e.g. ``CLOUDOPT_DB__URL=postgresql+psycopg://user:pw@localhost/cloudopt``.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from cloudopt.config import get_config

_engines: dict[str, Engine] = {}


def _is_memory_sqlite(url) -> bool:
    return url.get_backend_name() == "sqlite" and url.database in (None, "", ":memory:")


def make_engine(url: str | None = None, echo: bool = False) -> Engine:
    """A new engine for ``url`` (default ``config.db.url``) with the SQLite settings applied."""
    url_s = url or get_config().db.url
    u = make_url(url_s)
    kwargs: dict = {"echo": echo, "future": True}
    if u.get_backend_name() == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False}
        if _is_memory_sqlite(u):
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url_s, **kwargs)
    if u.get_backend_name() == "sqlite":
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return engine


def get_engine(url: str | None = None) -> Engine:
    """Process-wide engine per URL (created on first use)."""
    url_s = url or get_config().db.url
    if url_s not in _engines:
        _engines[url_s] = make_engine(url_s)
    return _engines[url_s]


def get_sessionmaker(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False, future=True)


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    """Commit on success, roll back on error, always close."""
    s = get_sessionmaker(engine)()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def dispose_all() -> None:
    for e in _engines.values():
        e.dispose()
    _engines.clear()
