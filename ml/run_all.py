"""Part 1 end to end (AC-0.4, AC-0.5, AC-3.8)::

    python -m ml.run_all [--seeds 42 1 2 3 4] [--skip-optional-models] [--results DIR] [--n-jobs N]

1. data      ``data/daily.csv`` and ``data/windows.csv`` (built once, then read from cache;
             the raw trace is downloaded only if ``daily.csv`` is missing)
2. split     first seed (default 42) -> ``split_seed42.json``
3. compare   Table A + ``model_choice.json``
4. evaluate  per-class CSV, Table C, Figures 1-3
5. seeds     Table B
6. cost      Table D (+ per-week breakdown)
7. save      ``models/`` bundle
8. summary   ``summary.md``; timings in ``run_info.json`` (the one non-deterministic file)

Everything is seeded; two runs from an empty results folder give identical CSV/JSON/MD
(and PNG) files apart from ``run_info.json``.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
import warnings
from pathlib import Path

import numpy as np

from cloudopt.config import get_config
from ml.cost_study import cost_study
from ml.data import build_daily_table, download, update_json
from ml.evaluate import evaluate
from ml.features import build_windows
from ml.save import save_bundle
from ml.split import split, write_split_json
from ml.summary import write_summary
from ml.train import RULE, compare, seeds_run, write_json

DEFAULT_SEEDS = [42, 1, 2, 3, 4]


def _versions() -> dict:
    import sklearn
    out = {"python": platform.python_version(), "numpy": np.__version__, "scikit-learn": sklearn.__version__,
           "platform": platform.platform(), "cpu_count": os.cpu_count()}
    for mod in ("pandas", "lightgbm", "xgboost"):
        try:
            out[mod] = __import__(mod).__version__
        except ImportError:
            out[mod] = None
    return out


def run(seeds=None, include_optional: bool = True, results_dir=None, n_jobs: int = -1,
        windows=None, log=print) -> dict:
    """Run the whole study into ``results_dir``. ``windows`` may be passed to skip the data step (tests)."""
    cfg = get_config()
    seeds = list(seeds or DEFAULT_SEEDS)
    results = Path(results_dir) if results_dir is not None else cfg.results_path
    results.mkdir(parents=True, exist_ok=True)
    tau = cfg.model.tau
    times: dict[str, float] = {}
    t_all = t0 = time.perf_counter()

    def lap(name):
        nonlocal t0
        times[f"{name}_seconds"] = round(time.perf_counter() - t0, 1)
        log(f"[{name}] {times[f'{name}_seconds']} s")
        t0 = time.perf_counter()

    if windows is None:
        if not (cfg.data_path / "windows.csv").exists() and not (cfg.data_path / "daily.csv").exists():
            download()
        daily = build_daily_table(results_dir=results)          # cached after the first build
        windows = build_windows(daily=daily, results_dir=results)
    lap("data")

    main_seed = seeds[0]
    sp = split(windows, seed=main_seed)
    write_split_json(sp, results)
    update_json(results / "data_summary.json", {"split": sp.sizes()})
    log(f"split seed {main_seed}: {sp.sizes()}")
    lap("split")

    cmp = compare(sp.train, sp.test, main_seed, include_optional, n_jobs, log=log)
    cmp.table.to_csv(results / "table_a_models.csv", index=False)
    write_json(results / "model_choice.json", cmp.choice)
    chosen = cmp.chosen
    lap("compare")

    rule_acc = float(cmp.table.loc[cmp.table["method"] == RULE, "test_accuracy"].iloc[0])
    ev = evaluate(cmp.fitted[chosen], chosen, sp.test, cmp.test_proba[chosen], results, main_seed, rule_acc)
    lap("evaluate")

    tb = seeds_run(windows, seeds, chosen, tau, n_jobs, cache={main_seed: (sp, cmp.fitted[chosen])}, log=log)
    tb.to_csv(results / "table_b_seeds.csv", index=False)
    lap("seeds")

    td, td_week = cost_study(sp.test, cmp.test_proba[chosen], tau=tau, model_name=chosen)
    td.to_csv(results / "table_d_cost.csv", index=False)
    td_week.to_csv(results / "table_d_cost_by_week.csv", index=False)
    lap("cost")

    save_bundle(cmp.fitted[chosen], chosen, results / "models", main_seed, n_train=len(sp.train))
    lap("save")

    data_summary = json.loads((results / "data_summary.json").read_text())
    top = ev["importance"]["feature"].tolist() if ev["importance"] is not None else []
    write_summary(results / "summary.md", data_summary=data_summary, split_sizes=sp.sizes(),
                  choice=cmp.choice, ta=cmp.table, per_class=ev["per_class"], tb=tb, tc=ev["coverage"],
                  td=td, tau=tau, top_features=top)
    lap("summary")

    times["study_total_seconds"] = round(time.perf_counter() - t_all, 1)
    times["models_and_seeds_seconds"] = round(times["compare_seconds"] + times["seeds_seconds"], 1)
    update_json(results / "run_info.json", {"run_all": {**times, "seeds": seeds,
                                                        "include_optional": include_optional,
                                                        "n_jobs": n_jobs, "versions": _versions()}})
    log(f"done in {times['study_total_seconds']} s -> {results}")
    return {"comparison": cmp, "evaluation": ev, "table_b": tb, "table_d": td, "split": sp, "times": times}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m ml.run_all", description="CloudOpt Part 1 study (Tables A-D, Figures 1-3, model bundle)")
    ap.add_argument("--seeds", type=int, nargs="+", default=DEFAULT_SEEDS,
                    help="VM-split seeds; the first is the main seed (default: 42 1 2 3 4)")
    ap.add_argument("--skip-optional-models", action="store_true", help="do not train LightGBM / XGBoost")
    ap.add_argument("--results", default=None, help="output folder (default: results/ from config.yaml)")
    ap.add_argument("--n-jobs", type=int, default=-1, help="parallel jobs for RF / boosting (default -1 = all cores)")
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=UserWarning)
    run(args.seeds, not args.skip_optional_models, args.results, args.n_jobs)


if __name__ == "__main__":
    sys.exit(main())
