"""Create the CloudOpt schema (AC-4.1).

    python -m db.init                      # uses config.db.url (sqlite:///cloudopt.db)
    python -m db.init --url sqlite:///x.db --drop
"""
from __future__ import annotations

import argparse

from sqlalchemy import Engine, inspect

from db.models import TABLES, Base
from db.session import get_engine, make_engine


def init_db(url: str | None = None, engine: Engine | None = None, drop: bool = False) -> Engine:
    """Create all seven tables (idempotent). ``drop=True`` drops them first."""
    engine = engine or (make_engine(url) if url else get_engine())
    if drop:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return engine


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Create the CloudOpt database schema")
    ap.add_argument("--url", help="database URL (default: config.db.url)")
    ap.add_argument("--drop", action="store_true", help="drop existing tables first")
    args = ap.parse_args(argv)
    engine = init_db(args.url, drop=args.drop)
    names = set(inspect(engine).get_table_names())
    print(f"schema ready at {engine.url.render_as_string(hide_password=True)}: "
          f"{', '.join(t for t in TABLES if t in names)}")


if __name__ == "__main__":
    main()
