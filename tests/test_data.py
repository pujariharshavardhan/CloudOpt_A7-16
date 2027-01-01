"""T2.1: VM loader and daily aggregation on the toy VM in tests/fixtures/vm_toy/.

Toy VM 1 (three monthly CSVs, comma separated, read with sep=None):

  201307/1.csv  2013-06-30 23:55 (1 sample, cpu 50)
                2013-07-01 00:00/05/10/15 UTC, written out of order, plus a
                duplicate of 00:05 (cpu 99, must be dropped -> first row wins)
                cpu % = 1, 3, 10, 2            mem KB of 8 GiB cap = 1, 2, 9000000 (>cap), 4 GiB
                net = rx+tx = 2, 4, 8, 4       disk = r+w = 10, 20, 40, 0
  201308/1.csv  2013-08-15 00:00/05/10:  cpu 20, 40, 60; cores 2, 4, 4; cap 16 GiB, mem 4, 8, 4 GiB
                net 10, 20, 30; disk 100, 0, 100
  201309/1.csv  2013-09-30 12:00 (1 sample)

Hand-computed for 2013-07-01 (p95 = numpy linear, std ddof=1):
  cpu_mean 4, cpu_p95 = 3 + 0.85*7 = 8.95, cpu_max 10, cpu_std = sqrt(50/3)
  mem_pct = 12.5, 25, 100 (clipped from 107.3), 50 -> mem_mean 46.875, mem_max 100
  net_mean 4.5, net_p95 = 4 + 0.85*4 = 7.4; disk_mean 17.5, disk_p95 = 20 + 0.85*20 = 37
  busy_frac 0.25 (only 10 % > 5 %), n_samples 4, cores 2, mem_gb 8
For 2013-08-15:
  cpu_mean 40, cpu_p95 = 40 + 0.9*20 = 58, cpu_max 60, cpu_std 20
  mem_mean 33.33, mem_max 50, net_mean 20, net_p95 29, disk_mean 66.67, disk_p95 100
  busy_frac 1, n_samples 3, cores 4 (median of 2, 4, 4), mem_gb 16
"""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.data import (DAILY_COLUMNS, LOG_COLUMNS, METRICS, build_daily_table, daily_rows,
                     load_vm, prepare_daily, vm_ids)

TOY = Path(__file__).parent / "fixtures" / "vm_toy"


@pytest.fixture(scope="module")
def vm():
    return load_vm(1, TOY)


@pytest.fixture(scope="module")
def daily(vm):
    return daily_rows(vm)


def test_metric_order():
    assert METRICS == ["cpu_mean", "cpu_p95", "cpu_max", "cpu_std", "mem_mean", "mem_max",
                       "net_mean", "net_p95", "disk_mean", "disk_p95", "busy_frac"]
    assert DAILY_COLUMNS == METRICS + ["n_samples", "cores", "mem_gb"]
    assert LOG_COLUMNS == ["net_mean", "net_p95", "disk_mean", "disk_p95"]


def test_load_vm_seconds_sorted_dedup(vm):
    assert vm["ts"].iloc[0] == pd.Timestamp("2013-06-30 23:55:00")   # seconds, not ms
    assert vm["ts"].is_monotonic_increasing and vm["ts"].is_unique
    assert len(vm) == 1 + 4 + 3 + 1                                  # duplicate dropped
    row = vm.loc[vm["ts"] == pd.Timestamp("2013-07-01 00:05:00")].iloc[0]
    assert row["cpu_pct"] == 3.0                                     # first occurrence kept
    assert list(vm.columns[:11]) == ["ts", "cores", "cpu_cap_mhz", "cpu_mhz", "cpu_pct",
                                     "mem_cap_kb", "mem_kb", "disk_r", "disk_w", "net_rx", "net_tx"]


def test_derived_columns(vm):
    jul = vm[vm["ts"].dt.date == pd.Timestamp("2013-07-01").date()]
    assert jul["mem_pct"].tolist() == [12.5, 25.0, 100.0, 50.0]     # clipped at 100
    assert jul["net"].tolist() == [2.0, 4.0, 8.0, 4.0]
    assert jul["disk"].tolist() == [10.0, 20.0, 40.0, 0.0]
    assert vm["mem_pct"].between(0, 100).all()


def test_daily_days(daily):
    assert list(daily.index.strftime("%Y-%m-%d")) == ["2013-06-30", "2013-07-01", "2013-08-15", "2013-09-30"]
    assert list(daily.columns) == DAILY_COLUMNS


def test_daily_hand_values_day1(daily):
    d = daily.loc["2013-07-01"]
    expected = dict(cpu_mean=4.0, cpu_p95=8.95, cpu_max=10.0, cpu_std=math.sqrt(50 / 3),
                    mem_mean=46.875, mem_max=100.0, net_mean=4.5, net_p95=7.4,
                    disk_mean=17.5, disk_p95=37.0, busy_frac=0.25,
                    n_samples=4, cores=2, mem_gb=8.0)
    for k, v in expected.items():
        assert d[k] == pytest.approx(v), k
    assert d["cpu_p95"] == pytest.approx(np.percentile([1, 3, 10, 2], 95))


def test_daily_hand_values_day2(daily):
    d = daily.loc["2013-08-15"]
    expected = dict(cpu_mean=40.0, cpu_p95=58.0, cpu_max=60.0, cpu_std=20.0,
                    mem_mean=100 / 3, mem_max=50.0, net_mean=20.0, net_p95=29.0,
                    disk_mean=200 / 3, disk_p95=100.0, busy_frac=1.0,
                    n_samples=3, cores=4, mem_gb=16.0)
    for k, v in expected.items():
        assert d[k] == pytest.approx(v), k


def test_prepare_daily_drops_and_logs(daily):
    p = prepare_daily(daily, min_samples=3)
    assert list(p.index.strftime("%Y-%m-%d")) == ["2013-07-01", "2013-08-15"]
    for c in METRICS:
        if c in LOG_COLUMNS:
            assert np.allclose(p[c], np.log1p(daily.loc[p.index, c])), c
        else:
            assert np.allclose(p[c], daily.loc[p.index, c]), c


def test_build_daily_table_on_toy(tmp_path):
    out = tmp_path / "daily.csv"
    res = tmp_path / "results"
    d = build_daily_table(root=TOY, out_path=out, results_dir=res, n_jobs=1, min_samples=3)
    assert out.exists() and len(d) == 2
    assert list(d.columns) == ["vm_id", "day"] + DAILY_COLUMNS
    summary = json.loads((res / "data_summary.json").read_text())
    assert summary["n_vms"] == 1
    assert summary["vm_days_before_drop"] == 4 and summary["vm_days_after_drop"] == 2
    assert "daily_table_seconds" in json.loads((res / "run_info.json").read_text())
    # second call reads the cache and restores the summary into a fresh results dir
    d2 = build_daily_table(root=TOY, out_path=out, results_dir=tmp_path / "r2", min_samples=3)
    pd.testing.assert_frame_equal(d, d2, check_dtype=False)
    assert json.loads((tmp_path / "r2" / "data_summary.json").read_text()) == summary


def test_vm_ids_toy():
    assert vm_ids(TOY) == [1]
