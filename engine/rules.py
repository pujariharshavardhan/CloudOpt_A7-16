"""Labelling rule A3 (AC-2.1) -- the one rule shared by the ML pipeline and the live engine.

Classes: IDLE = 0, UNDERUTILIZED = 1, ACTIVE = 2, decided on a 7-day block of daily rows:

* Idle          if max(cpu_p95) < 5 %  and  mean(expm1(net_mean)) < 5 KB/s
* Underutilized if max(cpu_p95) < 40 % and  max(mem_max) < 50 %  and  cores >= 2
* Active        otherwise

Daily rows store ``net_mean`` as log1p(KB/s) (``ml.data.prepare_daily``); the rule
undoes that with ``expm1`` before comparing with the 5 KB/s threshold. Missing
days (NaN rows after calendar reindexing) are ignored; a block with no valid
day at all cannot be labelled (``ValueError``).
Thresholds come from ``config.yaml`` (``thresholds``) unless passed explicitly.
"""
from __future__ import annotations

import warnings
from typing import Mapping

import numpy as np
import pandas as pd

from cloudopt.config import Thresholds, get_config

IDLE, UNDERUTILIZED, ACTIVE = 0, 1, 2
LABELS = {IDLE: "Idle", UNDERUTILIZED: "Underutilized", ACTIVE: "Active"}


def _thr(thresholds: Thresholds | None) -> Thresholds:
    return get_config().thresholds if thresholds is None else thresholds


def label_arrays(cpu_p95: np.ndarray, net_mean_log: np.ndarray, mem_max: np.ndarray,
                 cores: float, thresholds: Thresholds | None = None) -> int:
    """Numpy core of ``label_window`` (NaN = missing day)."""
    t = _thr(thresholds)
    cpu_p95 = np.asarray(cpu_p95, dtype=float)
    if np.all(np.isnan(cpu_p95)):
        raise ValueError("cannot label a block without any valid day")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        cpu = np.nanmax(cpu_p95)
        net = np.nanmean(np.expm1(np.asarray(net_mean_log, dtype=float)))
        mem = np.nanmax(np.asarray(mem_max, dtype=float))
    if cpu < t.idle_cpu_pct and net < t.idle_net_kbps:
        return IDLE
    if cpu < t.under_cpu_pct and mem < t.under_mem_pct and cores >= t.under_min_cores:
        return UNDERUTILIZED
    return ACTIVE


def label_window(days: pd.DataFrame, cores: float, thresholds: Thresholds | None = None) -> int:
    """Label a 7-day block of daily rows (columns ``cpu_p95``, ``net_mean`` (log1p), ``mem_max``)."""
    return label_arrays(days["cpu_p95"].to_numpy(), days["net_mean"].to_numpy(),
                        days["mem_max"].to_numpy(), cores, thresholds)


def single_day_idle(row: Mapping | pd.Series, thresholds: Thresholds | None = None) -> bool:
    """Single-day Idle test used for ``idle_days``: cpu_p95 < 5 and expm1(net_mean) < 5 KB/s.

    A missing day (NaN) is not idle.
    """
    t = _thr(thresholds)
    cpu, net = float(row["cpu_p95"]), float(row["net_mean"])
    return bool(cpu < t.idle_cpu_pct and np.expm1(net) < t.idle_net_kbps)


def single_day_idle_array(cpu_p95: np.ndarray, net_mean_log: np.ndarray,
                          thresholds: Thresholds | None = None) -> np.ndarray:
    """Vectorised ``single_day_idle`` (NaN -> False)."""
    t = _thr(thresholds)
    with np.errstate(invalid="ignore"):
        return (np.asarray(cpu_p95) < t.idle_cpu_pct) & (np.expm1(np.asarray(net_mean_log)) < t.idle_net_kbps)
