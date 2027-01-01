"""Window features (AC-2.2, AC-2.3) -- shared by the ML pipeline and the live engine.

For a prediction day ``t`` the history is the 14 calendar days t-14 ... t-1
(daily rows from ``ml.data.daily_rows`` + ``prepare_daily``, i.e. net/disk in
log1p). For each of the 11 daily metrics (``ml.data.METRICS`` order) six stats:

* ``mean``, ``max``, ``min``   over the valid history days
* ``last7_mean``               mean of t-7 ... t-1
* ``trend``                    mean(t-7 ... t-1) - mean(t-14 ... t-8)
* ``yesterday``                value on t-1 (NaN if that day is missing)

-> 66 features, then ``idle_days`` (history days passing ``single_day_idle``),
``cores``, ``mem_gb``, ``dow`` (day of week of t, Monday = 0) and ``rule_label``
(``label_window`` on the last 7 history days) = 71. Missing days are NaN and
skipped; a stat with no valid input is NaN.

``FEATURE_NAMES`` is the single ordered list; the saved model stores it and the
live engine refuses to predict if it differs.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from cloudopt.config import Thresholds, get_config
from engine.rules import label_arrays, single_day_idle_array
from ml.data import METRICS

STATS = ["mean", "max", "min", "last7_mean", "trend", "yesterday"]
EXTRA_FEATURES = ["idle_days", "cores", "mem_gb", "dow", "rule_label"]
FEATURE_NAMES: list[str] = [f"{m}_{s}" for m in METRICS for s in STATS] + EXTRA_FEATURES

_I_CPU_P95 = METRICS.index("cpu_p95")
_I_NET_MEAN = METRICS.index("net_mean")
_I_MEM_MAX = METRICS.index("mem_max")


def features_array(history: np.ndarray, cores: float, mem_gb: float, dow: int,
                   thresholds: Thresholds | None = None) -> np.ndarray:
    """Core computation: ``history`` is a (14, 11) array, rows t-14 ... t-1, columns ``METRICS``.

    Missing days are all-NaN rows. Returns the 71 values in ``FEATURE_NAMES`` order.
    """
    h = np.asarray(history, dtype=float)
    n_hist = get_config().windows.history_days
    if h.shape != (n_hist, len(METRICS)):
        raise ValueError(f"history must be ({n_hist}, {len(METRICS)}), got {h.shape}")
    half = n_hist // 2
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        last7 = np.nanmean(h[half:], axis=0)
        first7 = np.nanmean(h[:half], axis=0)
        stats = np.column_stack([
            np.nanmean(h, axis=0),
            np.nanmax(h, axis=0),
            np.nanmin(h, axis=0),
            last7,
            last7 - first7,
            h[-1],
        ])                                                # (11, 6): metric-major like FEATURE_NAMES
    idle_days = int(single_day_idle_array(h[:, _I_CPU_P95], h[:, _I_NET_MEAN], thresholds).sum())
    try:
        rule = float(label_arrays(h[half:, _I_CPU_P95], h[half:, _I_NET_MEAN], h[half:, _I_MEM_MAX],
                                  cores, thresholds))
    except ValueError:                                    # no valid day in the last 7
        rule = np.nan
    return np.concatenate([stats.ravel(), [idle_days, cores, mem_gb, dow, rule]])


def history_matrix(history_days: pd.DataFrame, t) -> np.ndarray:
    """Reindex daily rows onto the 14-day calendar t-14 ... t-1 -> (14, 11) array.

    ``history_days`` is indexed by day (or has a ``day`` column); rows outside the
    calendar are ignored, missing days become NaN rows.
    """
    t = pd.Timestamp(t).normalize()
    d = history_days.set_index("day") if "day" in history_days.columns else history_days
    d = d.copy()
    d.index = pd.to_datetime(d.index).normalize()
    n_hist = get_config().windows.history_days
    cal = pd.date_range(t - pd.Timedelta(days=n_hist), periods=n_hist, freq="D")
    return d.reindex(cal)[METRICS].to_numpy(dtype=float)


def build_features(history_days: pd.DataFrame, cores: float, mem_gb: float, t,
                   thresholds: Thresholds | None = None) -> pd.Series:
    """One feature row for prediction day ``t`` (AC-2.2), indexed by ``FEATURE_NAMES``."""
    t = pd.Timestamp(t).normalize()
    vals = features_array(history_matrix(history_days, t), cores, mem_gb, t.dayofweek, thresholds)
    return pd.Series(vals, index=FEATURE_NAMES, name=t)
