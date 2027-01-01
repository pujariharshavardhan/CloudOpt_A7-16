"""T2.2: labelling rule A3 (AC-2.1). Daily net values are stored as log1p(KB/s)."""
import numpy as np
import pandas as pd
import pytest

from engine.rules import (ACTIVE, IDLE, UNDERUTILIZED, label_window, single_day_idle,
                          single_day_idle_array)


def week(cpu_p95=2.0, net_kbps=1.0, mem_max=30.0, cpu_max=None, n=7):
    return pd.DataFrame({
        "cpu_p95": np.full(n, cpu_p95, dtype=float),
        "cpu_max": np.full(n, cpu_p95 if cpu_max is None else cpu_max, dtype=float),
        "net_mean": np.log1p(np.full(n, net_kbps, dtype=float)),
        "mem_max": np.full(n, mem_max, dtype=float),
    })


def test_idle():
    assert label_window(week(cpu_p95=4.9, net_kbps=4.9), cores=4) == IDLE


def test_underutilized():
    assert label_window(week(cpu_p95=30, mem_max=40), cores=2) == UNDERUTILIZED


def test_active_cpu_or_memory():
    assert label_window(week(cpu_p95=40.0, mem_max=10), cores=8) == ACTIVE   # 40 is not < 40
    assert label_window(week(cpu_p95=10, mem_max=50.0), cores=8) == ACTIVE   # 50 is not < 50


def test_one_core_cannot_be_underutilized():
    assert label_window(week(cpu_p95=10, mem_max=10), cores=1) == ACTIVE
    assert label_window(week(cpu_p95=10, mem_max=10), cores=2) == UNDERUTILIZED


def test_one_core_can_still_be_idle():
    assert label_window(week(cpu_p95=1, net_kbps=0), cores=1) == IDLE


def test_net_log1p_is_undone():
    # stored as log1p(6) ~= 1.95 (< 5 if read raw) must read back as 6 KB/s and block Idle
    d = week(cpu_p95=1, net_kbps=6.0, mem_max=10)
    assert d["net_mean"].iloc[0] == pytest.approx(np.log1p(6.0))
    assert label_window(d, cores=4) == UNDERUTILIZED
    assert not single_day_idle(d.iloc[0])


def test_net_uses_mean_over_week():
    d = week(cpu_p95=1, net_kbps=1.0)
    d.loc[0, "net_mean"] = np.log1p(20.0)            # mean = (20 + 6*1)/7 = 3.71 < 5
    assert label_window(d, cores=4) == IDLE
    d.loc[1, "net_mean"] = np.log1p(20.0)            # mean = (40 + 5)/7 = 6.43 >= 5
    assert label_window(d, cores=4) == UNDERUTILIZED


def test_single_cpu_spike_day_stays_idle():
    d = week(cpu_p95=1.0, net_kbps=0.5)
    d.loc[3, "cpu_max"] = 100.0                      # brief spike: max high, p95 low
    d.loc[3, "cpu_p95"] = 4.0
    assert label_window(d, cores=2) == IDLE


def test_missing_days_ignored():
    d = week(cpu_p95=1.0)
    d.loc[[2, 5]] = np.nan
    assert label_window(d, cores=2) == IDLE
    with pytest.raises(ValueError):
        label_window(d.iloc[[2]], cores=2)


def test_single_day_idle():
    assert single_day_idle({"cpu_p95": 4.99, "net_mean": np.log1p(4.99)})
    assert not single_day_idle({"cpu_p95": 5.0, "net_mean": 0.0})
    assert not single_day_idle({"cpu_p95": np.nan, "net_mean": np.nan})
    arr = single_day_idle_array(np.array([1, 6, np.nan, 1]), np.log1p([1, 1, 1, 7]))
    assert arr.tolist() == [True, False, False, False]
