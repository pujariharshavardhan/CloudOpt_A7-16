"""T3.6: model bundle, run_all determinism (AC-0.4) and summary (AC-3.7) on the small slice."""
import json

import pytest

from engine.features import FEATURE_NAMES
from ml import run_all
from ml.save import load_bundle
from study_slice import windows_slice

OUTPUTS = ["table_a_models.csv", "model_choice.json", "per_class_seed42.csv", "table_b_seeds.csv",
           "table_c_coverage.csv", "table_d_cost.csv", "table_d_cost_by_week.csv", "feature_importance.csv",
           "split_seed42.json", "data_summary.json", "summary.md", "fig1_coverage_vs_accuracy.png",
           "fig2_confusion.png", "fig3_feature_importance.png", "models/feature_names.json",
           "models/thresholds.json", "models/model.joblib"]


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    w = windows_slice()
    dirs = [tmp_path_factory.mktemp(f"run{i}") for i in (1, 2)]
    for d in dirs:
        run_all.run(seeds=[42, 1], include_optional=False, results_dir=d, n_jobs=2, windows=w, log=lambda *_: None)
    return dirs


def test_outputs_exist_and_identical(two_runs):
    a, b = two_runs
    for f in OUTPUTS:
        assert (a / f).exists(), f
        if not f.endswith(".joblib"):
            assert (a / f).read_bytes() == (b / f).read_bytes(), f
    assert "run_all" in json.loads((a / "run_info.json").read_text())


def test_bundle(two_runs, tmp_path):
    a = two_runs[0]
    assert json.loads((a / "models/feature_names.json").read_text()) == FEATURE_NAMES
    model, names, thr = load_bundle(a / "models")
    assert names == FEATURE_NAMES and thr["tau"] == 0.8 and thr["seed"] == 42
    assert thr["price_per_vcpu_hour"] == 0.048 and thr["thresholds"]["idle_cpu_pct"] == 5.0
    assert thr["model"] == json.loads((a / "model_choice.json").read_text())["chosen_model"]
    # a tampered feature list is refused (AC-2.3)
    for f in ("model.joblib", "thresholds.json"):
        (tmp_path / f).write_bytes((a / "models" / f).read_bytes())
    (tmp_path / "feature_names.json").write_text(json.dumps(FEATURE_NAMES[::-1]))
    with pytest.raises(ValueError):
        load_bundle(tmp_path)


def test_summary_lists_every_soft_target(two_runs):
    md = (two_runs[0] / "summary.md").read_text()
    for target in ("Majority-class test accuracy", "Threshold-rule test accuracy", "Chosen model test accuracy",
                   "Chosen model test macro-F1", "Chosen model CV accuracy", "Accuracy at τ = 0.8",
                   "Coverage at τ = 0.8", "Accuracy at τ = 0.95", "Coverage at τ = 0.95",
                   "5-seed model mean accuracy", "Dangerous stops, model (all) < rule",
                   "Dangerous stops, model at τ = 0.8", "Correct savings at τ = 0.8", "Parity test"):
        assert target in md, target
    assert "| met |" in md or "| not met |" in md


def test_cli_flags():
    ap_args = []
    orig = run_all.run
    try:
        run_all.run = lambda *a, **k: ap_args.append((a, k))
        run_all.main(["--seeds", "42", "7", "--skip-optional-models", "--results", "x"])
    finally:
        run_all.run = orig
    (args, _), = ap_args
    assert args == ([42, 7], False, "x", -1)
