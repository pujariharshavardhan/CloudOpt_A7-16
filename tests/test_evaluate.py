"""T3.3: per-class report, coverage table, figures (on the slice comparison of test_train)."""
import numpy as np
import pytest

from engine.features import FEATURE_NAMES
from ml.evaluate import TAUS, coverage_table, evaluate, per_class_report
from ml.models import RF, make_rf
from ml.split import split
from ml.train import X_of, top_proba
from study_slice import windows_slice


@pytest.fixture(scope="module")
def evaluated(tmp_path_factory):
    out = tmp_path_factory.mktemp("eval")
    s = split(windows_slice(), seed=42)
    model = make_rf(42, n_jobs=2).fit(X_of(s.train), s.train["y"])
    proba = model.predict_proba(X_of(s.test))
    return out, s, proba, evaluate(model, RF, s.test, proba, out, seed=42, rule_accuracy=0.8)


def test_coverage_monotone_and_tau0_is_accuracy(evaluated):
    _, s, proba, ev = evaluated
    cov = ev["coverage"]
    assert cov["tau"].tolist() == TAUS
    assert cov.loc[0, "coverage"] == 1.0
    assert (np.diff(cov["coverage"]) <= 0).all()
    pred, _ = top_proba(proba)
    assert cov.loc[0, "accuracy"] == pytest.approx((pred == s.test["y"].to_numpy()).mean(), abs=1e-4)


def test_coverage_table_hand():
    proba = np.array([[0.9, 0.05, 0.05], [0.2, 0.7, 0.1], [0.1, 0.1, 0.8], [0.5, 0.3, 0.2]])
    t = coverage_table([0, 2, 2, 0], proba, [0, 0.75, 0.95]).set_index("tau")
    assert t.loc[0, "accuracy"] == 0.75 and t.loc[0.75, "coverage"] == 0.5 and t.loc[0.75, "accuracy"] == 1.0
    assert t.loc[0.95, "n_covered"] == 0 and np.isnan(t.loc[0.95, "accuracy"])


def test_per_class_report_hand():
    r = per_class_report([0, 0, 1, 2], [0, 1, 1, 2]).set_index("class")
    assert r.loc["Idle", "recall"] == 0.5 and r.loc["Underutilized", "precision"] == 0.5
    assert r.loc["macro avg", "support"] == 4


def test_files_and_importance(evaluated):
    out, _, _, ev = evaluated
    for f in ("per_class_seed42.csv", "table_c_coverage.csv", "fig1_coverage_vs_accuracy.png",
              "fig2_confusion.png", "fig3_feature_importance.png", "feature_importance.csv"):
        assert (out / f).stat().st_size > (10_000 if f.endswith(".png") else 50), f
    imp = ev["importance"]
    assert sorted(imp["feature"]) == sorted(FEATURE_NAMES)
    assert "rule_label" in imp["feature"].head(10).tolist()
