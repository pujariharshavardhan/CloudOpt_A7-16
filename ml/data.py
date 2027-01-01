"""Bitbrains dataset: download (AC-1.1), VM loader (AC-1.2/1.3), daily aggregation (AC-1.4/1.5).

Pipeline::

    load_vm(vm_id)          5-minute samples of one VM, three months concatenated
      -> daily_rows(df)     one row per UTC calendar day: 11 metrics + n_samples, cores, mem_gb
      -> prepare_daily(d)   drop days with n_samples < 200, log1p on net/disk columns
    build_daily_table()     all 500 VMs in parallel -> data/daily.csv

``daily_rows`` and ``prepare_daily`` are the shared code path: the live engine
(``engine/analyse.py``, AC-5.2) calls exactly these on metrics from the database.

Run ``python -m ml.data [--force]`` to (re)build ``data/daily.csv``.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from cloudopt.config import get_config

# Short names, in the column order of the Bitbrains CSVs (AC-1.2).
RAW_COLUMNS = ["ts", "cores", "cpu_cap_mhz", "cpu_mhz", "cpu_pct", "mem_cap_kb",
               "mem_kb", "disk_r", "disk_w", "net_rx", "net_tx"]

# The 11 daily metrics, fixed order (AC-1.4). engine/features.py builds FEATURE_NAMES from this.
METRICS = ["cpu_mean", "cpu_p95", "cpu_max", "cpu_std", "mem_mean", "mem_max",
           "net_mean", "net_p95", "disk_mean", "disk_p95", "busy_frac"]
DAILY_EXTRA = ["n_samples", "cores", "mem_gb"]
DAILY_COLUMNS = METRICS + DAILY_EXTRA
# Columns stored as log1p(KB/s) in daily.csv (AC-1.5). Undo with np.expm1 before thresholds.
LOG_COLUMNS = ["net_mean", "net_p95", "disk_mean", "disk_p95"]


# ---------------------------------------------------------------------------- download

def bitbrains_dir() -> Path:
    return get_config().data_path / "bitbrains"


def _month_complete(folder: Path, expected: int) -> bool:
    return folder.is_dir() and len(list(folder.glob("*.csv"))) == expected


def download(dest: str | Path | None = None, force: bool = False) -> Path:
    """Sparse-checkout ``bitbrains/2013{07,08,09}`` into ``data/bitbrains/<month>/``.

    Skips (no network) when every month folder already holds exactly
    ``files_per_month`` (500) CSVs. Only the three month folders and the
    repository root files (LICENSE) are fetched; ``bitbrains/1201308`` is not.
    Returns the ``data/bitbrains`` path.
    """
    cfg = get_config()
    dest = Path(dest) if dest is not None else bitbrains_dir()
    months, expected = cfg.data.months, cfg.data.files_per_month
    if not force and all(_month_complete(dest / m, expected) for m in months):
        return dest

    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        git = ["git", "-c", "advice.detachedHead=false"]
        subprocess.run(git + ["clone", "--quiet", "--filter=blob:none", "--no-checkout",
                              "--depth", "1", cfg.data.repo_url, str(repo)], check=True)
        subprocess.run(git + ["-C", str(repo), "sparse-checkout", "set", "--cone",
                              *[f"bitbrains/{m}" for m in months]], check=True)
        subprocess.run(git + ["-C", str(repo), "checkout", "--quiet"], check=True)
        for m in months:
            target = dest / m
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(repo / "bitbrains" / m), str(target))
            n = len(list(target.glob("*.csv")))
            if n != expected:
                raise RuntimeError(f"{target}: expected {expected} CSVs, found {n}")
        if (repo / "LICENSE").exists():
            shutil.copy(repo / "LICENSE", dest / "LICENSE")
    return dest


# ---------------------------------------------------------------------------- loading

def vm_ids(root: str | Path | None = None) -> list[int]:
    """VM ids present in every month folder, sorted numerically."""
    root = Path(root) if root is not None else bitbrains_dir()
    sets = [{int(p.stem) for p in (root / m).glob("*.csv") if p.stem.isdigit()}
            for m in get_config().data.months]
    return sorted(set.intersection(*sets)) if sets else []


def _read_month(path: Path) -> pd.DataFrame:
    # sep=None + python engine sniffs the delimiter as the Guide prescribes (the
    # original GWA files are ';\t'-separated, this redistribution uses ','). Measured
    # at ~0.06 s per file here, i.e. ~1.5 min for all 1,500 files on one core,
    # so the faster "detect once, pass sep explicitly" fallback is not needed.
    df = pd.read_csv(path, sep=None, engine="python")
    if df.shape[1] != len(RAW_COLUMNS) or not str(df.columns[0]).lower().startswith("timestamp"):
        raise ValueError(f"{path}: unexpected columns {list(df.columns)}")
    df.columns = RAW_COLUMNS
    return df


def load_vm(vm_id: int | str, root: str | Path | None = None) -> pd.DataFrame:
    """All samples of one VM over the configured months (AC-1.2, AC-1.3).

    Timestamps are Unix *seconds* (header says [ms]; F2) -> tz-naive UTC ``ts``.
    Sorted by ``ts``, duplicate timestamps dropped (first kept). Adds
    ``mem_pct`` (0-100, NaN if capacity is 0), ``net`` and ``disk`` (KB/s).
    """
    root = Path(root) if root is not None else bitbrains_dir()
    parts = [_read_month(root / m / f"{vm_id}.csv")
             for m in get_config().data.months if (root / m / f"{vm_id}.csv").exists()]
    if not parts:
        raise FileNotFoundError(f"no CSVs for VM {vm_id} under {root}")
    df = pd.concat(parts, ignore_index=True)
    df["ts"] = pd.to_datetime(df["ts"].astype("int64"), unit="s")
    df = (df.sort_values("ts", kind="mergesort")
            .drop_duplicates("ts", keep="first")
            .reset_index(drop=True))
    cap = df["mem_cap_kb"].where(df["mem_cap_kb"] > 0)
    df["mem_pct"] = (100.0 * df["mem_kb"] / cap).clip(0.0, 100.0)
    df["net"] = df["net_rx"] + df["net_tx"]
    df["disk"] = df["disk_r"] + df["disk_w"]
    return df


# ---------------------------------------------------------------------------- daily rows

def daily_rows(vm_df: pd.DataFrame, busy_cpu_pct: float | None = None) -> pd.DataFrame:
    """Aggregate samples to one row per UTC calendar day (AC-1.4).

    Input columns: ``ts`` (datetime, UTC), ``cpu_pct``, ``mem_pct``, ``net``, ``disk``,
    ``cores``, ``mem_cap_kb``. Returns a frame indexed by ``day`` (midnight
    timestamps) with columns ``DAILY_COLUMNS``:
    the 11 ``METRICS`` in fixed order, then ``n_samples``, ``cores`` (median),
    ``mem_gb`` (median capacity / 1024**2).

    Conventions: p95 = linear interpolation (``numpy.percentile`` default);
    ``cpu_std`` is the sample std (ddof=1, pandas default); ``busy_frac`` = share
    of samples with ``cpu_pct > 5`` (``thresholds.idle_cpu_pct``). Values are raw
    KB/s here -- the log1p step is ``prepare_daily``.
    """
    thr = get_config().thresholds.idle_cpu_pct if busy_cpu_pct is None else busy_cpu_pct
    day = pd.to_datetime(vm_df["ts"]).dt.floor("D").rename("day")
    g = vm_df.groupby(day, sort=True)
    cpu, mem, net, disk = g["cpu_pct"], g["mem_pct"], g["net"], g["disk"]
    out = pd.DataFrame({
        "cpu_mean": cpu.mean(),
        "cpu_p95": cpu.quantile(0.95),
        "cpu_max": cpu.max(),
        "cpu_std": cpu.std(),
        "mem_mean": mem.mean(),
        "mem_max": mem.max(),
        "net_mean": net.mean(),
        "net_p95": net.quantile(0.95),
        "disk_mean": disk.mean(),
        "disk_p95": disk.quantile(0.95),
        "busy_frac": (vm_df["cpu_pct"] > thr).groupby(day, sort=True).mean(),
        "n_samples": g.size(),
        "cores": g["cores"].median(),
        "mem_gb": g["mem_cap_kb"].median() / 1024.0 ** 2,
    })
    out.index.name = "day"
    return out[DAILY_COLUMNS]


def prepare_daily(daily: pd.DataFrame, min_samples: int | None = None) -> pd.DataFrame:
    """Drop days with fewer than ``min_samples`` (200) samples and apply log1p to ``LOG_COLUMNS``."""
    min_samples = get_config().windows.min_samples_per_day if min_samples is None else min_samples
    out = daily.loc[daily["n_samples"] >= min_samples].copy()
    out[LOG_COLUMNS] = np.log1p(out[LOG_COLUMNS])
    return out


# ---------------------------------------------------------------------------- full table

def update_json(path: Path, values: dict) -> dict:
    """Merge ``values`` into a JSON object file (created if missing), sorted keys."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    data.update(values)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return data


def _vm_daily(vm_id: int, root: Path) -> pd.DataFrame:
    d = daily_rows(load_vm(vm_id, root))
    d.insert(0, "vm_id", vm_id)
    return d.reset_index()


def build_daily_table(root: str | Path | None = None, out_path: str | Path | None = None,
                      results_dir: str | Path | None = None, n_jobs: int = -1,
                      force: bool = False, min_samples: int | None = None) -> pd.DataFrame:
    """All VMs -> ``data/daily.csv`` (AC-1.5).

    Columns: ``vm_id, day`` (YYYY-MM-DD) + ``DAILY_COLUMNS``; net/disk columns
    are log1p. Cached: if ``out_path`` exists and not ``force`` it is read back.
    Counts go to ``results/data_summary.json`` (deterministic; also kept next to
    the cache in ``data/daily_meta.json`` so a cache hit can restore them), the
    build time to ``results/run_info.json`` (AC-3.8; the one non-deterministic file).
    """
    cfg = get_config()
    root = Path(root) if root is not None else bitbrains_dir()
    out_path = Path(out_path) if out_path is not None else cfg.data_path / "daily.csv"
    results_dir = Path(results_dir) if results_dir is not None else cfg.results_path
    meta_path = out_path.with_name(out_path.stem + "_meta.json")
    min_samples = cfg.windows.min_samples_per_day if min_samples is None else min_samples

    if out_path.exists() and not force:
        daily = pd.read_csv(out_path)
        if meta_path.exists():
            update_json(results_dir / "data_summary.json", json.loads(meta_path.read_text()))
        return daily

    t0 = time.perf_counter()
    ids = vm_ids(root)
    if not ids:
        raise FileNotFoundError(f"no Bitbrains CSVs under {root}; run download() first")
    frames = Parallel(n_jobs=n_jobs)(delayed(_vm_daily)(i, root) for i in ids)
    raw = pd.concat(frames, ignore_index=True)
    daily = prepare_daily(raw, min_samples).reset_index(drop=True)
    daily["day"] = pd.to_datetime(daily["day"]).dt.strftime("%Y-%m-%d")
    daily = daily[["vm_id", "day"] + DAILY_COLUMNS].sort_values(["vm_id", "day"], kind="mergesort")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    daily.to_csv(out_path, index=False)
    runtime = time.perf_counter() - t0

    meta = {
        "n_vms": len(ids),
        "n_vms_with_days": int(daily["vm_id"].nunique()),
        "vm_days_before_drop": int(len(raw)),
        "vm_days_after_drop": int(len(daily)),
        "vm_days_dropped_lt_min_samples": int(len(raw) - len(daily)),
        "min_samples_per_day": int(min_samples),
        "first_day": str(daily["day"].min()),
        "last_day": str(daily["day"].max()),
        "n_samples_total": int(raw["n_samples"].sum()),
    }
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    update_json(results_dir / "data_summary.json", meta)
    update_json(results_dir / "run_info.json", {"daily_table_seconds": round(runtime, 1)})
    return daily


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Build data/daily.csv from the Bitbrains trace")
    ap.add_argument("--force", action="store_true", help="rebuild even if data/daily.csv exists")
    ap.add_argument("--n-jobs", type=int, default=-1)
    args = ap.parse_args(argv)
    download()
    t0 = time.perf_counter()
    daily = build_daily_table(force=args.force, n_jobs=args.n_jobs)
    print(f"daily table: {len(daily):,} VM-days from {daily['vm_id'].nunique()} VMs "
          f"in {time.perf_counter() - t0:.1f} s")


if __name__ == "__main__":
    main()
