"""T2.3: FEATURE_NAMES, build_features and build_windows (AC-2.2, AC-2.3).

Hand-built 21-day toy VM, days 2013-07-01 ... 2013-07-21 (index i = 0 ... 20),
cores 4, mem_gb 8. Prediction day t = 2013-07-15 (i = 14, a Monday) ->
history = 07-01 ... 07-14 (i = 0 ... 13), future = 07-15 ... 07-21 (i = 14 ... 20).

History values:
  cpu_mean  = i                       -> mean 6.5, max 13, min 0, last7_mean = mean(7..13) = 10,
                                         trend = 10 - mean(0..6) = 10 - 3 = 7, yesterday = 13
  cpu_p95   = 2 for i < 10, 50 after  -> mean 220/14 = 15.714, max 50, min 2,
                                         last7_mean = (3*2 + 4*50)/7 = 29.43, trend = 29.43 - 2 = 27.43
  net_mean  = log1p(1 KB/s), except i = 3: log1p(10)
  busy_frac = i / 13; all other metrics constant (trend 0, min = max = mean)
  idle_days = days with cpu_p95 < 5 and net < 5 KB/s = i in 0..9 except 3 = 9
  rule_label on i = 7..13: max cpu_p95 = 50 >= 40 -> Active (2)
  dow = 0 (Monday)
Future: cpu_p95 1, net 1 KB/s, mem_max 30 -> y = Idle (0).
With day i = 13 removed: yesterday = NaN, cpu_mean max 12, last7_mean = mean(7..12) = 9.5.
"""
import json

import numpy as np
import pandas as pd
import pytest

from engine.features import FEATURE_NAMES, build_features
from engine.rules import ACTIVE, IDLE
from ml.data import METRICS
from ml.features import build_windows, make_windows

T = pd.Timestamp("2013-07-15")


def toy_daily(vm_id=7, n=21, drop=()):
    i = np.arange(n, dtype=float)
    hist = i < 14
    d = pd.DataFrame({
        "vm_id": vm_id,
        "day": pd.date_range("2013-07-01", periods=n, freq="D").strftime("%Y-%m-%d"),
        "cpu_mean": np.where(hist, i, 3.0),
        "cpu_p95": np.where(hist, np.where(i < 10, 2.0, 50.0), 1.0),
        "cpu_max": 60.0, "cpu_std": 1.0, "mem_mean": 20.0, "mem_max": 30.0,
        "net_mean": np.where(i == 3, np.log1p(10.0), np.log1p(1.0)),
        "net_p95": np.log1p(2.0), "disk_mean": np.log1p(2.0), "disk_p95": np.log1p(2.0),
        "busy_frac": i / 13,
        "n_samples": 288, "cores": 4.0, "mem_gb": 8.0,
    })
    return d.drop(index=list(drop)).reset_index(drop=True)


def test_feature_names():
    assert len(FEATURE_NAMES) == 71 and len(set(FEATURE_NAMES)) == 71
    assert FEATURE_NAMES[:6] == ["cpu_mean_mean", "cpu_mean_max", "cpu_mean_min",
                                 "cpu_mean_last7_mean", "cpu_mean_trend", "cpu_mean_yesterday"]
    assert FEATURE_NAMES[60:66] == [f"busy_frac_{s}" for s in
                                    ("mean", "max", "min", "last7_mean", "trend", "yesterday")]
    assert FEATURE_NAMES[66:] == ["idle_days", "cores", "mem_gb", "dow", "rule_label"]
    assert [n[: -len("_mean")] for n in FEATURE_NAMES[:66:6]] == METRICS


def test_build_features_hand_values():
    f = build_features(toy_daily().set_index("day"), cores=4, mem_gb=8.0, t=T)
    assert list(f.index) == FEATURE_NAMES
    expect = {
        "cpu_mean_mean": 6.5, "cpu_mean_max": 13, "cpu_mean_min": 0,
        "cpu_mean_last7_mean": 10, "cpu_mean_trend": 7, "cpu_mean_yesterday": 13,
        "cpu_p95_mean": 220 / 14, "cpu_p95_max": 50, "cpu_p95_min": 2,
        "cpu_p95_last7_mean": 206 / 7, "cpu_p95_trend": 206 / 7 - 2, "cpu_p95_yesterday": 50,
        "mem_max_mean": 30, "mem_max_trend": 0,
        "net_mean_max": np.log1p(10), "net_mean_min": np.log1p(1),
        "busy_frac_yesterday": 1.0, "busy_frac_min": 0.0,
        "idle_days": 9, "cores": 4, "mem_gb": 8, "dow": 0, "rule_label": ACTIVE,
    }
    for k, v in expect.items():
        assert f[k] == pytest.approx(v), k
    # rows after t-1 (the future) must not leak into the features
    assert f["cpu_p95_min"] == 2


def test_build_features_missing_day_is_nan():
    f = build_features(toy_daily(drop=[13]), cores=4, mem_gb=8.0, t=T)   # 'day' column form
    assert np.isnan(f["cpu_mean_yesterday"])
    assert f["cpu_mean_max"] == 12
    assert f["cpu_mean_last7_mean"] == pytest.approx(9.5)


def test_build_features_empty_last_week_gives_nan_rule():
    f = build_features(toy_daily(drop=range(7, 21)), cores=4, mem_gb=8.0, t=T)
    assert np.isnan(f["rule_label"]) and np.isnan(f["cpu_mean_last7_mean"])


def test_window_matches_build_features():
    w, stats = make_windows(toy_daily(), n_jobs=1)
    assert len(w) == 1 and stats == {"candidates": 1, "skipped_history": 0, "skipped_future": 0}
    row = w.iloc[0]
    assert row["vm_id"] == 7 and row["window_start"] == "2013-07-15"
    assert row["y"] == IDLE
    f = build_features(toy_daily().set_index("day"), 4, 8.0, T)
    np.testing.assert_allclose(row[FEATURE_NAMES].to_numpy(float), f.to_numpy(float), rtol=0, atol=1e-12)
    assert list(w.columns) == ["vm_id", "window_start", *FEATURE_NAMES, "y"]


@pytest.mark.parametrize("drop,kept", [
    ([4, 5], True),          # 12 valid history days -> kept
    ([4, 5, 6], False),      # 11 valid history days -> skipped
    ([16], True),            # 6 valid future days -> kept
    ([16, 17], False),       # 5 valid future days -> skipped
])
def test_validity_rules(drop, kept):
    w, stats = make_windows(toy_daily(drop=drop), n_jobs=1)
    assert (len(w) == 1) is kept
    assert stats["candidates"] == 1


def test_sliding_and_target_uses_future_week():
    # 23 days -> candidates t = 07-15, 07-16, 07-17; y comes from t..t+6 only
    d = toy_daily(n=23)
    d.loc[d["day"] == "2013-07-23", "cpu_p95"] = 90.0       # only inside the third window's future
    w, stats = make_windows(d, n_jobs=1)
    assert w["window_start"].tolist() == ["2013-07-15", "2013-07-16", "2013-07-17"]
    assert w["y"].tolist() == [IDLE, IDLE, ACTIVE]
    assert w["dow"].tolist() == [0, 1, 2]


def test_build_windows_caches_and_records(tmp_path):
    daily = pd.concat([toy_daily(vm_id=1), toy_daily(vm_id=2, n=23)], ignore_index=True)
    out, res = tmp_path / "windows.csv", tmp_path / "results"
    w = build_windows(daily, out_path=out, results_dir=res, n_jobs=1)
    assert out.exists() and len(w) == 4
    s = json.loads((res / "data_summary.json").read_text())
    assert s["n_windows"] == 4 and s["n_features"] == 71
    assert s["class_counts"] == {"Idle": 4, "Underutilized": 0, "Active": 0}
    assert s["class_share_pct"]["Idle"] == 100.0
    w2 = build_windows(None, out_path=out, results_dir=tmp_path / "r2")      # cache hit
    pd.testing.assert_frame_equal(w, w2, check_dtype=False)
    assert json.loads((tmp_path / "r2" / "data_summary.json").read_text())["n_windows"] == 4


def test_real_windows_match_build_features():
    """If the real data has been built: 25 random windows equal build_features on daily.csv."""
    from cloudopt.config import get_config
    data = get_config().data_path
    if not (data / "windows.csv").exists() or not (data / "daily.csv").exists():
        pytest.skip("data/windows.csv not built on this machine")
    daily = pd.read_csv(data / "daily.csv")
    w = pd.read_csv(data / "windows.csv")
    assert list(w.columns) == ["vm_id", "window_start", *FEATURE_NAMES, "y"]
    for _, row in w.sample(25, random_state=0).iterrows():
        vm = daily[daily["vm_id"] == row["vm_id"]].set_index("day")
        f = build_features(vm, row["cores"], row["mem_gb"], row["window_start"])
        np.testing.assert_allclose(row[FEATURE_NAMES].to_numpy(float), f.to_numpy(float),
                                   rtol=0, atol=1e-9, equal_nan=True)
