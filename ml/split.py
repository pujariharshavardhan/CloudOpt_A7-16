"""VM-level train/test split (AC-3.1, Step 5).

* ``ids`` = sorted integer VM ids present in the windows table (500 for Bitbrains).
* ``perm = numpy.random.default_rng(seed).permutation(ids)``; the first
  ``round(test_frac * n)`` ids of ``perm`` are the **test VMs** (150), the rest train.
* Train windows = train VMs whose *target* ends by the cut-off:
  ``window_start + (future_days - 1) <= train_cutoff`` (t + 6 <= 2013-08-31).
* Test windows  = test VMs with ``window_start >= test_start`` (2013-09-01).

``window_start`` is t, the first day of the target week (history t-14 ... t-1).
The spec's wording "window_start + 20 days" counted from the history start; with
t as the key it is t + 6 (same windows).

``results/split_seed<seed>.json`` (``{"seed", "test_vms", "train_vms"}``) is also
read by the simulated AWS adapter, which replays test VMs only (AC-4.3).
Run ``python -m ml.split [--seed 42]`` to (re)write it.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cloudopt.config import get_config


@dataclass(frozen=True)
class Split:
    seed: int
    train_vms: list[int]
    test_vms: list[int]
    train: pd.DataFrame
    test: pd.DataFrame

    def sizes(self) -> dict:
        return {"seed": self.seed, "n_train_vms": len(self.train_vms), "n_test_vms": len(self.test_vms),
                "n_train_windows": int(len(self.train)), "n_test_windows": int(len(self.test))}


def split_vms(ids, seed: int, test_frac: float) -> tuple[list[int], list[int]]:
    """(train_vms, test_vms), both sorted. Test = first round(test_frac * n) of the seeded permutation."""
    ids = np.array(sorted(int(i) for i in set(ids)))
    perm = np.random.default_rng(seed).permutation(ids)
    n_test = int(round(test_frac * len(ids)))
    test = sorted(int(i) for i in perm[:n_test])
    train = sorted(int(i) for i in perm[n_test:])
    return train, test


def split(windows: pd.DataFrame, seed: int | None = None, test_frac: float | None = None) -> Split:
    """Split the windows table by VM and by time (AC-3.1)."""
    cfg = get_config()
    seed = cfg.split.seed if seed is None else int(seed)
    test_frac = cfg.split.test_fraction if test_frac is None else float(test_frac)
    train_vms, test_vms = split_vms(windows["vm_id"].unique(), seed, test_frac)

    start = pd.to_datetime(windows["window_start"])
    target_end = start + pd.Timedelta(days=cfg.windows.future_days - 1)
    is_test_vm = windows["vm_id"].isin(test_vms)
    train_mask = ~is_test_vm & (target_end <= pd.Timestamp(cfg.split.train_cutoff))
    test_mask = is_test_vm & (start >= pd.Timestamp(cfg.split.test_start))
    return Split(seed, train_vms, test_vms,
                 windows.loc[train_mask].reset_index(drop=True),
                 windows.loc[test_mask].reset_index(drop=True))


def split_json_path(results_dir: str | Path, seed: int) -> Path:
    return Path(results_dir) / f"split_seed{seed}.json"


def write_split_json(s: Split, results_dir: str | Path) -> Path:
    path = split_json_path(results_dir, s.seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"seed": s.seed, "test_vms": s.test_vms, "train_vms": s.train_vms}
    body = ",\n ".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in payload.items())
    path.write_text("{" + body + "}\n")
    return path


def load_test_vms(results_dir: str | Path | None = None, seed: int | None = None) -> list[int]:
    """Test VM ids of a saved split (for the simulated adapter)."""
    cfg = get_config()
    seed = cfg.split.seed if seed is None else seed
    path = split_json_path(results_dir or cfg.results_path, seed)
    return json.loads(path.read_text())["test_vms"]


def main(argv: list[str] | None = None) -> None:
    from ml.features import build_windows
    ap = argparse.ArgumentParser(description="Write results/split_seed<seed>.json")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--results", default=None)
    args = ap.parse_args(argv)
    cfg = get_config()
    results = Path(args.results) if args.results else cfg.results_path
    s = split(build_windows(results_dir=results), seed=args.seed)
    print(write_split_json(s, results), s.sizes())


if __name__ == "__main__":
    main()
