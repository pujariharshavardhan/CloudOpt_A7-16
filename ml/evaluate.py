"""Evaluation of the chosen model on the test windows (AC-3.3, Step 7).

* ``per_class_report``  -> ``results/per_class_seed<seed>.csv`` (precision / recall / F1 / support)
* ``confusion_matrix``  -> ``results/fig2_confusion.png``
* ``coverage_table``    -> ``results/table_c_coverage.csv`` and ``results/fig1_coverage_vs_accuracy.png``
  (coverage = share of test windows whose top class probability >= tau; accuracy on those)
* ``importance_table``  -> ``results/feature_importance.csv`` and ``results/fig3_feature_importance.png`` (top 20)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

from engine.features import FEATURE_NAMES
from engine.rules import LABELS
from ml import plots
from ml.models import feature_importances
from ml.train import CLASSES, gated_accuracy, top_proba

TAUS = [0.0, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95]


def per_class_report(y, pred) -> pd.DataFrame:
    p, r, f, s = precision_recall_fscore_support(y, pred, labels=CLASSES, zero_division=0)
    df = pd.DataFrame({"class_id": CLASSES, "class": [LABELS[c] for c in CLASSES],
                       "precision": p, "recall": r, "f1": f, "support": s})
    macro = {"class_id": "", "class": "macro avg", "precision": p.mean(), "recall": r.mean(),
             "f1": f.mean(), "support": int(s.sum())}
    df = pd.concat([df, pd.DataFrame([macro])], ignore_index=True)
    for c in ("precision", "recall", "f1"):
        df[c] = df[c].astype(float).round(4)
    return df


def coverage_table(y, proba, taus=TAUS) -> pd.DataFrame:
    pred, conf = top_proba(proba)
    rows = []
    for t in taus:
        acc, cov, n = gated_accuracy(y, pred, conf, t)
        keep = conf >= t
        f1 = f1_score(np.asarray(y)[keep], pred[keep], average="macro", labels=CLASSES, zero_division=0) if n else np.nan
        rows.append({"tau": t, "coverage": round(cov, 4), "accuracy": round(acc, 4),
                     "macro_f1": round(float(f1), 4), "n_covered": n, "n_total": int(len(conf))})
    return pd.DataFrame(rows)


def importance_table(model) -> pd.DataFrame | None:
    imp = feature_importances(model)
    if imp is None:
        return None
    df = pd.DataFrame({"feature": FEATURE_NAMES, "importance": np.round(imp, 6)})
    df = df.sort_values("importance", ascending=False, kind="stable").reset_index(drop=True)
    df.insert(0, "rank", np.arange(1, len(df) + 1))
    return df


def evaluate(model, model_name: str, test: pd.DataFrame, proba, results_dir, seed: int,
             rule_accuracy: float | None = None, taus=TAUS) -> dict:
    """Write per-class CSV, Table C, Figures 1-3. Returns the tables."""
    results_dir = Path(results_dir)
    y = test["y"].to_numpy()
    pred, _ = top_proba(proba)

    per_class = per_class_report(y, pred)
    per_class.to_csv(results_dir / f"per_class_seed{seed}.csv", index=False)

    cm = confusion_matrix(y, pred, labels=CLASSES)
    plots.confusion_figure(cm, [LABELS[c] for c in CLASSES], results_dir / "fig2_confusion.png", model_name)

    cov = coverage_table(y, proba, taus)
    cov.to_csv(results_dir / "table_c_coverage.csv", index=False)
    plots.coverage_figure(cov, results_dir / "fig1_coverage_vs_accuracy.png", model_name, rule_accuracy)

    imp = importance_table(model)
    if imp is not None:
        imp.to_csv(results_dir / "feature_importance.csv", index=False)
        kind = "impurity importance" if hasattr(model, "steps") and "Forest" in model_name else "importance"
        plots.importance_figure(imp["feature"].tolist(), imp["importance"].to_numpy(),
                                results_dir / "fig3_feature_importance.png", model_name, kind=kind)
    return {"per_class": per_class, "confusion": cm, "coverage": cov, "importance": imp}
