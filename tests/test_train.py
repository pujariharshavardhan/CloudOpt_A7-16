"""T3.2 / T3.4: model comparison and seed robustness on a small real slice (tests/study_slice.py)."""
import numpy as np
import pandas as pd
import pytest

from ml.models import LGBM, LR, RF, XGB, make_models, optional_available
from ml.split import split
from ml.train import MAJORITY, RULE, compare, majority_class, rule_predict, seeds_run
from study_slice import windows_slice


@pytest.fixture(scope="module")
def comparison():
    s = split(windows_slice(), seed=42)
    return s, compare(s.train, s.test, seed=42, n_jobs=2, log=lambda *_: None)


def test_make_models_and_optional_guard():
    models, skipped = make_models(42, include_optional=False)
    assert list(models) == [LR, RF] and set(skipped) == {LGBM, XGB}
    rf = models[RF].steps[-1][1]
    assert (rf.n_estimators, rf.min_samples_leaf, rf.class_weight, rf.random_state) == (400, 3, "balanced", 42)
    models, skipped = make_models(42)
    for name, ok in optional_available().items():
        assert (name in models) == ok and (name in skipped) == (not ok)


def test_table_a_rows_and_choice(comparison):
    _, c = comparison
    t = c.table
    expected = [MAJORITY, RULE, LR, RF, LGBM, XGB]
    assert t["method"].tolist() == expected                      # one row per model (+ skipped notes) + 2 baselines
    trained = t[(t["kind"] == "model") & t["cv_accuracy"].notna()]
    assert c.chosen == trained.loc[trained["cv_accuracy"].idxmax(), "method"]
    assert t.loc[t["chosen"], "method"].tolist() == [c.chosen]
    assert c.choice["cv_accuracy"][c.chosen] == trained["cv_accuracy"].max()
    for m in trained["method"]:
        assert 0.4 < t.set_index("method").loc[m, "test_accuracy"] <= 1


def test_baselines():
    y = np.array([2, 0, 0, 1, 2, 0])
    assert majority_class(y) == 0
    assert majority_class([1, 2, 1, 2]) == 1                     # tie -> lowest id
    df = pd.DataFrame({"rule_label": [0.0, np.nan, 2.0]})
    assert rule_predict(df).tolist() == [0, 2, 2]


def test_seeds_run_table(comparison):
    s, c = comparison
    w = windows_slice()
    kw = dict(model_name=LR, tau=0.8, n_jobs=2, log=lambda *_: None)
    tb = seeds_run(w, [42, 1, 2, 3, 4], **kw)
    assert tb["seed"].tolist() == ["42", "1", "2", "3", "4", "mean", "std"]
    assert {"model_accuracy", "rule_accuracy", "model_accuracy_at_0.8", "coverage_at_0.8"} <= set(tb.columns)
    assert tb.loc[5, "model_accuracy"] == pytest.approx(tb.loc[:4, "model_accuracy"].mean(), abs=1e-4)
    pd.testing.assert_frame_equal(tb, seeds_run(w, [42, 1, 2, 3, 4], **kw))    # deterministic
