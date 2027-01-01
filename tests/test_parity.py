"""AC-5.3 (O5) parity: the same Bitbrains test VM through the study pipeline (``ml/``) and
through the platform (simulated adapter -> collector -> metrics table -> ``engine.analyse``)
gives identical features (1e-9), rule label, predicted class and probability.

Study path:    load_vm -> daily_rows -> prepare_daily -> ml.features.vm_windows -> window
               whose window_start is the trace date of the platform's analysis day -> model
Platform path: SimulatedAdapter(start) -> collector.run -> engine.analyse.run(as_of)

Dates are aligned with ``to_trace_time``. The simulated start is week-aligned
(``aligned_start``) so the simulated weekday equals the trace weekday and ``dow`` matches.
"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

from cloudopt.aws.simulated import SimulatedAdapter, aligned_start
from collector.collect import run as collect
from conftest import START, needs_data
from engine.analyse import run as analyse
from engine.features import FEATURE_NAMES
from ml.data import daily_rows, load_vm, prepare_daily
from ml.features import vm_windows

pytestmark = needs_data
ALIGNED = aligned_start(START)            # 2026-11-15, a Sunday like the trace anchor 2013-09-15


def study_window(vm_id: int, trace_day: dt.date) -> pd.Series:
    d = prepare_daily(daily_rows(load_vm(vm_id))).reset_index()
    d.insert(0, "vm_id", vm_id)
    w, _ = vm_windows(d)
    row = w[w["window_start"] == trace_day.isoformat()]
    assert len(row) == 1, f"VM {vm_id} has no study window starting {trace_day}"
    return row.iloc[0]


def platform_run(session, start: dt.date, days_forward: int = 0):
    sim = SimulatedAdapter(start=start)
    collect(sim, session)
    for _ in range(days_forward):
        sim.advance(1)
        collect(sim, session)
    return sim


@pytest.mark.parametrize("days_forward", [0, 3])
def test_parity_every_replayed_vm(session, bundle, days_forward):
    sim = platform_run(session, ALIGNED, days_forward)
    as_of = sim.today()
    result = analyse(session, bundle, as_of)
    trace_day = sim.to_trace_time(dt.datetime.combine(as_of, dt.time())).date()
    checked = 0
    for row in result.rows:
        if row.resource_type != "ec2":
            continue
        vm = sim.source_vm(row.resource_id)
        ref = study_window(vm, trace_day)
        x_ml = ref[FEATURE_NAMES].to_numpy(dtype=float)
        x_live = row.features[FEATURE_NAMES].to_numpy(dtype=float)
        np.testing.assert_allclose(x_live, x_ml, rtol=0, atol=1e-9, equal_nan=True,
                                   err_msg=f"{row.resource_id} (VM {vm})")
        assert ref["rule_label"] == row.features["rule_label"]

        cls_ml, conf_ml, proba_ml = bundle.predict(pd.DataFrame([ref[FEATURE_NAMES].astype(float)]))
        assert {0: "idle", 1: "underutilized", 2: "active"}[int(cls_ml[0])] == row.predicted_state
        assert conf_ml[0] == pytest.approx(row.confidence, abs=1e-12)
        assert list(row.probabilities.values()) == pytest.approx(list(proba_ml[0]), abs=1e-12)
        checked += 1
    assert checked == 13


def test_unaligned_start_differs_only_in_day_of_week(session, bundle):
    """With a start that is not week-aligned the replayed weekdays shift: every feature but
    ``dow`` is still identical -- the calendar is the only thing the simulation changes."""
    assert (START - ALIGNED).days % 7 != 0
    sim = platform_run(session, START)
    row = analyse(session, bundle, sim.today()).by_id("i-sim-102")
    trace_day = sim.to_trace_time(dt.datetime.combine(sim.today(), dt.time())).date()
    ref = study_window(102, trace_day)
    other = [f for f in FEATURE_NAMES if f != "dow"]
    np.testing.assert_allclose(row.features[other].to_numpy(float), ref[other].to_numpy(float),
                               rtol=0, atol=1e-9, equal_nan=True)
    assert row.features["dow"] == START.weekday() != ref["dow"]
