"""Sliding windows over the daily table (AC-2.2, Step 4) -> ``data/windows.csv``.

Per VM the daily rows are reindexed to a complete calendar (first to last day of
that VM; missing days = NaN). Every day ``t`` with 14 calendar days before it and
7 from it on is a candidate window:

* history t-14 ... t-1 must have >= 12 valid days, future t ... t+6 >= 6, else skipped;
* features = ``engine.features.features_array`` (the same code ``build_features`` uses);
* ``cores`` / ``mem_gb`` = values on the last valid history day (the configuration an
  inventory would report on day t); the target uses the cores of the last valid future day;
* ``y`` = ``engine.rules.label_window`` on the future 7 days.

Columns: ``vm_id, window_start`` (= t, YYYY-MM-DD), the 71 ``FEATURE_NAMES``, ``y``.
Run ``python -m ml.features [--force]``.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from cloudopt.config import get_config
from engine.features import FEATURE_NAMES, features_array
from engine.rules import LABELS, label_arrays
from ml.data import METRICS, build_daily_table, update_json

_I_CPU_P95, _I_NET_MEAN, _I_MEM_MAX = (METRICS.index(c) for c in ("cpu_p95", "net_mean", "mem_max"))


def vm_windows(vm_daily: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """All valid windows of one VM. ``vm_daily``: rows of one VM with ``day`` + daily columns."""
    w = get_config().windows
    vm_id = vm_daily["vm_id"].iloc[0]
    d = vm_daily.assign(day=pd.to_datetime(vm_daily["day"])).set_index("day").sort_index()
    cal = pd.date_range(d.index.min(), d.index.max(), freq="D")
    d = d.reindex(cal)
    x = d[METRICS].to_numpy(dtype=float)
    cores = d["cores"].to_numpy(dtype=float)
    mem_gb = d["mem_gb"].to_numpy(dtype=float)
    valid = d["n_samples"].notna().to_numpy()
    csum = np.concatenate([[0], np.cumsum(valid)])
    H, F = w.history_days, w.future_days

    rows, starts, ys = [], [], []
    stats = {"candidates": 0, "skipped_history": 0, "skipped_future": 0}
    for i in range(H, len(cal) - F + 1):
        stats["candidates"] += 1
        if csum[i] - csum[i - H] < w.min_valid_history_days:
            stats["skipped_history"] += 1
            continue
        if csum[i + F] - csum[i] < w.min_valid_future_days:
            stats["skipped_future"] += 1
            continue
        hv = np.flatnonzero(valid[i - H:i])[-1] + i - H        # last valid history day
        fv = np.flatnonzero(valid[i:i + F])[-1] + i             # last valid future day
        rows.append(features_array(x[i - H:i], cores[hv], mem_gb[hv], cal[i].dayofweek))
        fut = x[i:i + F]
        ys.append(label_arrays(fut[:, _I_CPU_P95], fut[:, _I_NET_MEAN], fut[:, _I_MEM_MAX], cores[fv]))
        starts.append(cal[i].strftime("%Y-%m-%d"))

    out = pd.DataFrame(np.array(rows).reshape(-1, len(FEATURE_NAMES)), columns=FEATURE_NAMES)
    out.insert(0, "window_start", starts)
    out.insert(0, "vm_id", vm_id)
    out["y"] = np.array(ys, dtype=int)
    return out, stats


def _chunk(frames: list[pd.DataFrame]):
    return [vm_windows(f) for f in frames]


def make_windows(daily: pd.DataFrame, n_jobs: int = -1) -> tuple[pd.DataFrame, dict]:
    """Windows for every VM in ``daily`` (no caching). Returns (windows, skip counts)."""
    groups = [g for _, g in daily.groupby("vm_id", sort=True)]
    n_chunks = max(1, min(len(groups), 4 * (abs(n_jobs) if n_jobs > 0 else 8)))
    chunks = [groups[k::n_chunks] for k in range(n_chunks)]
    results = [r for part in Parallel(n_jobs=n_jobs)(delayed(_chunk)(c) for c in chunks) for r in part]
    frames = [r[0] for r in results if len(r[0])]
    windows = (pd.concat(frames, ignore_index=True) if frames
               else pd.DataFrame(columns=["vm_id", "window_start", *FEATURE_NAMES, "y"]))
    windows = windows.sort_values(["vm_id", "window_start"], kind="mergesort").reset_index(drop=True)
    for c in ("idle_days", "dow", "y"):
        windows[c] = windows[c].astype(int)
    totals = {k: int(sum(r[1][k] for r in results)) for k in results[0][1]} if results else {}
    return windows, totals


def build_windows(daily: pd.DataFrame | None = None, out_path: str | Path | None = None,
                  results_dir: str | Path | None = None, n_jobs: int = -1,
                  force: bool = False) -> pd.DataFrame:
    """Build (or read the cached) ``data/windows.csv`` and record counts (AC-2.2).

    Counts and class shares are merged into ``results/data_summary.json`` (also kept
    in ``data/windows_meta.json`` for cache hits); runtime into ``results/run_info.json``.
    """
    cfg = get_config()
    out_path = Path(out_path) if out_path is not None else cfg.data_path / "windows.csv"
    results_dir = Path(results_dir) if results_dir is not None else cfg.results_path
    meta_path = out_path.with_name(out_path.stem + "_meta.json")

    if out_path.exists() and not force:
        windows = pd.read_csv(out_path)
        if meta_path.exists():
            update_json(results_dir / "data_summary.json", json.loads(meta_path.read_text()))
        return windows

    t0 = time.perf_counter()
    if daily is None:
        daily = build_daily_table(results_dir=results_dir)
    windows, skips = make_windows(daily, n_jobs=n_jobs)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    windows.to_csv(out_path, index=False)
    runtime = time.perf_counter() - t0

    counts = windows["y"].value_counts().reindex(list(LABELS), fill_value=0)
    n = len(windows)
    meta = {
        "n_windows": int(n),
        "n_vms_with_windows": int(windows["vm_id"].nunique()),
        "window_candidates": skips.get("candidates", 0),
        "windows_skipped_history_lt_min": skips.get("skipped_history", 0),
        "windows_skipped_future_lt_min": skips.get("skipped_future", 0),
        "window_start_first": str(windows["window_start"].min()) if n else None,
        "window_start_last": str(windows["window_start"].max()) if n else None,
        "class_counts": {LABELS[k]: int(v) for k, v in counts.items()},
        "class_share_pct": {LABELS[k]: round(100.0 * v / n, 2) if n else 0.0 for k, v in counts.items()},
        "n_features": len(FEATURE_NAMES),
    }
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    update_json(results_dir / "data_summary.json", meta)
    update_json(results_dir / "run_info.json", {"windows_seconds": round(runtime, 1)})
    return windows


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Build data/windows.csv from data/daily.csv")
    ap.add_argument("--force", action="store_true", help="rebuild even if data/windows.csv exists")
    ap.add_argument("--n-jobs", type=int, default=-1)
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    w = build_windows(force=args.force, n_jobs=args.n_jobs)
    shares = (w["y"].value_counts(normalize=True).sort_index() * 100).round(1).tolist()
    print(f"windows: {len(w):,} from {w['vm_id'].nunique()} VMs, class share % "
          f"(Idle/Under/Active) {shares}, {time.perf_counter() - t0:.1f} s")


if __name__ == "__main__":
    main()
