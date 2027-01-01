"""Model comparison (AC-3.2) and robustness over seeds (AC-3.4).

``compare(train, test, seed)``
    5-fold ``GroupKFold`` (groups = vm_id) CV accuracy on the training windows for
    every model of ``ml.models.make_models`` and the two baselines (majority class
    of the training fold; ``rule_label``), then fit on all training windows and
    score accuracy and macro-F1 on the test windows. The final model is the one
    with the highest CV accuracy among the trained models (baselines cannot be
    saved as a model); ties go to the earlier model in Table A order. The test
    set is never used for the choice.

``seeds_run(windows, seeds, model_name)``
    For each seed: re-split, fit the chosen model with ``random_state = seed``,
    report test accuracy, rule accuracy, accuracy and coverage at tau. Plus a mean row.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import GroupKFold

from cloudopt.config import get_config
from engine.features import FEATURE_NAMES
from engine.rules import ACTIVE
from ml.models import make_model, make_models
from ml.split import split

MAJORITY, RULE = "Majority class", "Threshold rule (rule_label)"
N_FOLDS = 5
CLASSES = [0, 1, 2]


def X_of(df: pd.DataFrame) -> pd.DataFrame:
    return df[FEATURE_NAMES]


def rule_predict(df: pd.DataFrame) -> np.ndarray:
    """The threshold-rule baseline: last-7-day label; an unlabelled history counts as Active."""
    return df["rule_label"].fillna(ACTIVE).astype(int).to_numpy()


def majority_class(y) -> int:
    counts = np.bincount(np.asarray(y, dtype=int), minlength=len(CLASSES))
    return int(np.argmax(counts))           # ties -> lowest class id, deterministic


def cv_accuracy(model, train: pd.DataFrame, n_folds: int = N_FOLDS) -> dict:
    """GroupKFold CV accuracy. ``model`` is an estimator or one of the baseline names."""
    X, y, groups = X_of(train), train["y"].to_numpy(), train["vm_id"].to_numpy()
    accs = []
    for tr, va in GroupKFold(n_splits=n_folds).split(X, y, groups):
        if model == MAJORITY:
            pred = np.full(len(va), majority_class(y[tr]))
        elif model == RULE:
            pred = rule_predict(train.iloc[va])
        else:
            est = clone(model).fit(X.iloc[tr], y[tr])
            pred = est.predict(X.iloc[va])
        accs.append(accuracy_score(y[va], np.asarray(pred).astype(int)))
    return {"cv_accuracy": float(np.mean(accs)), "cv_std": float(np.std(accs))}


def top_proba(proba: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(predicted class, its probability) from a predict_proba matrix with classes 0, 1, 2."""
    proba = np.asarray(proba, dtype=float)
    return proba.argmax(axis=1), proba.max(axis=1)


@dataclass
class Comparison:
    table: pd.DataFrame                    # Table A
    choice: dict                           # model_choice.json payload
    fitted: dict = field(default_factory=dict)   # name -> fitted estimator
    test_pred: dict = field(default_factory=dict)  # name -> predicted classes on test
    test_proba: dict = field(default_factory=dict)  # name -> predict_proba on test

    @property
    def chosen(self) -> str:
        return self.choice["chosen_model"]


def _row(method, kind, cv, y_test, pred, note=""):
    return {"method": method, "kind": kind,
            "cv_accuracy": round(cv["cv_accuracy"], 4) if cv else np.nan,
            "cv_std": round(cv["cv_std"], 4) if cv else np.nan,
            "test_accuracy": round(accuracy_score(y_test, pred), 4) if pred is not None else np.nan,
            "test_macro_f1": round(f1_score(y_test, pred, average="macro", labels=CLASSES, zero_division=0), 4)
            if pred is not None else np.nan,
            "note": note}


def compare(train: pd.DataFrame, test: pd.DataFrame, seed: int, include_optional: bool = True,
            n_jobs: int = -1, n_folds: int = N_FOLDS, log=print) -> Comparison:
    """Table A: CV on train (GroupKFold by VM), fit on train, score on test."""
    models, skipped = make_models(seed, include_optional, n_jobs)
    y_tr, y_te = train["y"].to_numpy(), test["y"].to_numpy()
    rows, fitted, preds, probas, cvs = [], {}, {}, {}, {}

    maj = majority_class(y_tr)
    rows.append(_row(MAJORITY, "baseline", cv_accuracy(MAJORITY, train, n_folds), y_te,
                     np.full(len(test), maj), note=f"always class {maj}"))
    rows.append(_row(RULE, "baseline", cv_accuracy(RULE, train, n_folds), y_te, rule_predict(test),
                     note="label_window on last 7 history days"))
    for name, est in models.items():
        cvs[name] = cv_accuracy(est, train, n_folds)
        fitted[name] = clone(est).fit(X_of(train), y_tr)
        probas[name] = fitted[name].predict_proba(X_of(test))
        preds[name] = top_proba(probas[name])[0]
        rows.append(_row(name, "model", cvs[name], y_te, preds[name]))
        log(f"  {name}: CV {cvs[name]['cv_accuracy']:.4f}  test {rows[-1]['test_accuracy']:.4f}")
    for name, reason in skipped.items():
        rows.append(_row(name, "model", None, y_te, None, note=reason))

    table = pd.DataFrame(rows)
    chosen = max(cvs, key=lambda n: (round(cvs[n]["cv_accuracy"], 10), -list(cvs).index(n)))
    table["chosen"] = table["method"] == chosen
    choice = {
        "chosen_model": chosen,
        "criterion": f"highest mean {n_folds}-fold GroupKFold (groups = vm_id) CV accuracy on the "
                     "training windows; the test set is not used",
        "seed": seed,
        "cv_accuracy": {n: round(c["cv_accuracy"], 4) for n, c in cvs.items()},
        "skipped": skipped,
        "n_train": int(len(train)), "n_test": int(len(test)),
    }
    return Comparison(table, choice, fitted, preds, probas)


def gated_accuracy(y, pred, conf, tau: float) -> tuple[float, float, int]:
    """(accuracy on samples with conf >= tau, coverage share, n covered)."""
    keep = np.asarray(conf) >= tau
    n = int(keep.sum())
    acc = float(accuracy_score(np.asarray(y)[keep], np.asarray(pred)[keep])) if n else float("nan")
    return acc, float(keep.mean()) if len(keep) else float("nan"), n


def seeds_run(windows: pd.DataFrame, seeds: list[int], model_name: str, tau: float | None = None,
              n_jobs: int = -1, cache: dict | None = None, log=print) -> pd.DataFrame:
    """Table B: per-seed test accuracy of the chosen model and the rule, accuracy/coverage at tau.

    ``cache`` may map seed -> (split, fitted model) to reuse the seed-42 fit of ``compare``.
    """
    tau = get_config().model.tau if tau is None else tau
    rows = []
    for s in seeds:
        if cache and s in cache:
            sp, model = cache[s]
        else:
            sp = split(windows, seed=s)
            model = make_model(model_name, s, n_jobs).fit(X_of(sp.train), sp.train["y"].to_numpy())
        y = sp.test["y"].to_numpy()
        pred, conf = top_proba(model.predict_proba(X_of(sp.test)))
        acc_t, cov_t, _ = gated_accuracy(y, pred, conf, tau)
        rows.append({"seed": str(s), "n_train": len(sp.train), "n_test": len(sp.test),
                     "model_accuracy": accuracy_score(y, pred),
                     "model_macro_f1": f1_score(y, pred, average="macro", labels=CLASSES, zero_division=0),
                     "rule_accuracy": accuracy_score(y, rule_predict(sp.test)),
                     f"model_accuracy_at_{tau:g}": acc_t, f"coverage_at_{tau:g}": cov_t})
        log(f"  seed {s}: {model_name} {rows[-1]['model_accuracy']:.4f}  rule {rows[-1]['rule_accuracy']:.4f}")
    t = pd.DataFrame(rows)
    num = [c for c in t.columns if c != "seed"]
    mean = {"seed": "mean", **t[num].mean().to_dict()}
    std = {"seed": "std", **t[num].std(ddof=1).to_dict()} if len(t) > 1 else None
    t = pd.concat([t, pd.DataFrame([mean] + ([std] if std else []))], ignore_index=True)
    t.insert(1, "model", model_name)
    for c in num:
        if c in ("n_train", "n_test"):
            t[c] = pd.Series([int(v) if float(v).is_integer() else round(float(v), 1) for v in t[c]],
                             dtype=object)
        else:
            t[c] = t[c].astype(float).round(4)
    return t


def write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return path
