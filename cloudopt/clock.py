"""Platform time: the simulated adapter's virtual clock, else wall-clock UTC.

Every engine step (collection window, analysis date, execution and undo timestamps,
realised-saving pro-rating) reads time through ``now_of(adapter)`` so a fast-forwarded
demo stays consistent. All values are naive UTC like the database columns.
"""
from __future__ import annotations

import datetime as dt


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def now_of(adapter=None) -> dt.datetime:
    """``adapter.now()`` when the adapter has a clock (simulated), else naive UTC now."""
    fn = getattr(adapter, "now", None)
    return fn() if callable(fn) else utcnow()


def today_of(adapter=None) -> dt.date:
    return now_of(adapter).date()
