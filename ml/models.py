"""Candidate models (AC-3.2, Step 6).

``make_models(seed)`` returns an ordered ``{name: estimator}`` dict:

* ``Logistic Regression`` -- pipeline: median imputer -> standard scaler -> LR (max_iter 2000)
* ``Random Forest``       -- 400 trees, min_samples_leaf 3, class_weight "balanced",
  random_state seed, n_jobs -1. Wrapped in a pipeline behind a median imputer so it
  runs on every scikit-learn >= 1.2 (native NaN support in trees only arrived in 1.4)
  and so the training medians travel with the saved model (AC-4.5).
* ``LightGBM`` / ``XGBoost`` -- 400 trees, learning rate 0.05, seed; only if importable.

Every estimator accepts a DataFrame with the 71 ``FEATURE_NAMES`` columns (NaN allowed)
and exposes ``predict_proba`` with classes [0, 1, 2]. ``feature_importances(model)``
unwraps pipelines.
"""
from __future__ import annotations

import importlib.util
import warnings

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

LR, RF, LGBM, XGB = "Logistic Regression", "Random Forest", "LightGBM", "XGBoost"
OPTIONAL = {LGBM: "lightgbm", XGB: "xgboost"}
N_TREES, LEARNING_RATE = 400, 0.05


def optional_available() -> dict[str, bool]:
    """Which optional model packages can be imported here."""
    return {name: importlib.util.find_spec(mod) is not None for name, mod in OPTIONAL.items()}


def make_rf(seed: int, n_jobs: int = -1) -> Pipeline:
    return Pipeline([
        ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("model", RandomForestClassifier(n_estimators=N_TREES, min_samples_leaf=3,
                                         class_weight="balanced", random_state=seed, n_jobs=n_jobs)),
    ])


def make_lr(seed: int) -> Pipeline:
    return Pipeline([
        ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scale", StandardScaler()),
        ("model", LogisticRegression(max_iter=2000, random_state=seed)),
    ])


def make_lgbm(seed: int, n_jobs: int = -1):
    from lightgbm import LGBMClassifier
    return LGBMClassifier(n_estimators=N_TREES, learning_rate=LEARNING_RATE, random_state=seed,
                          n_jobs=n_jobs, deterministic=True, force_row_wise=True, verbose=-1)


def make_xgb(seed: int, n_jobs: int = -1):
    from xgboost import XGBClassifier
    return XGBClassifier(n_estimators=N_TREES, learning_rate=LEARNING_RATE, random_state=seed,
                         n_jobs=n_jobs, tree_method="hist", objective="multi:softprob",
                         eval_metric="mlogloss")


def make_models(seed: int, include_optional: bool = True, n_jobs: int = -1) -> tuple[dict, dict]:
    """Return (models, skipped). ``skipped`` maps a model name to the reason it is absent."""
    models = {LR: make_lr(seed), RF: make_rf(seed, n_jobs)}
    skipped: dict[str, str] = {}
    avail = optional_available()
    for name, factory in ((LGBM, make_lgbm), (XGB, make_xgb)):
        if not include_optional:
            skipped[name] = "skipped (--skip-optional-models)"
        elif not avail[name]:
            skipped[name] = f"not run on this machine ({OPTIONAL[name]} not installed)"
        else:
            models[name] = factory(seed, n_jobs)
    return models, skipped


def make_model(name: str, seed: int, n_jobs: int = -1):
    """One model by name (used for the seed study of the chosen model)."""
    factories = {LR: lambda: make_lr(seed), RF: lambda: make_rf(seed, n_jobs),
                 LGBM: lambda: make_lgbm(seed, n_jobs), XGB: lambda: make_xgb(seed, n_jobs)}
    return factories[name]()


def final_estimator(model):
    return model.steps[-1][1] if isinstance(model, Pipeline) else model


def feature_importances(model) -> np.ndarray | None:
    """Impurity (RF) / split-gain-normalised (boosting) importances, or |coef| mean for LR."""
    est = final_estimator(model)
    if hasattr(est, "feature_importances_"):
        imp = np.asarray(est.feature_importances_, dtype=float)
        return imp / imp.sum() if imp.sum() > 0 else imp
    if hasattr(est, "coef_"):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            imp = np.abs(est.coef_).mean(axis=0)
        return imp / imp.sum()
    return None
