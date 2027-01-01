"""Model bundle (AC-3.6, Step 9): what the live engine loads.

``results/models/``
    ``model.joblib``        the fitted chosen model (sklearn-compatible, ``predict_proba`` on a
                            DataFrame with the ``FEATURE_NAMES`` columns -> classes [0, 1, 2])
    ``feature_names.json``  JSON list == ``engine.features.FEATURE_NAMES``
    ``thresholds.json``     A3 thresholds, tau, price, hours/month, seed, model name, class labels,
                            training date

``load_bundle(dir)`` returns ``(model, feature_names, thresholds)`` and refuses
(``ValueError``) if the saved feature list differs from ``FEATURE_NAMES`` (AC-2.3).

The training date is today's UTC date, or the date of ``SOURCE_DATE_EPOCH`` when set
(reproducible builds); two runs on the same day give byte-identical JSON.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import joblib

from cloudopt.config import get_config
from engine.features import FEATURE_NAMES
from engine.rules import LABELS

MODEL_FILE, FEATURES_FILE, THRESHOLDS_FILE = "model.joblib", "feature_names.json", "thresholds.json"


def training_date() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    d = (dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc) if epoch
         else dt.datetime.now(dt.timezone.utc))
    return d.date().isoformat()


def save_bundle(model, model_name: str, out_dir, seed: int, n_train: int | None = None) -> Path:
    cfg = get_config()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out_dir / MODEL_FILE, compress=3)
    (out_dir / FEATURES_FILE).write_text(json.dumps(FEATURE_NAMES, indent=1) + "\n")
    meta = {
        "model": model_name,
        "classes": {str(k): v for k, v in LABELS.items()},
        "thresholds": cfg.thresholds.model_dump(),
        "tau": cfg.model.tau,
        "price_per_vcpu_hour": cfg.cost.price_per_vcpu_hour,
        "hours_per_month": cfg.cost.hours_per_month,
        "waste_fraction": {"Idle": 1.0, "Underutilized": 0.5, "Active": 0.0},
        "windows": cfg.windows.model_dump(),
        "seed": seed,
        "train_cutoff": cfg.split.train_cutoff.isoformat(),
        "n_train_windows": n_train,
        "n_features": len(FEATURE_NAMES),
        "training_date": training_date(),
    }
    (out_dir / THRESHOLDS_FILE).write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    return out_dir


def load_bundle(model_dir=None):
    """(model, feature_names, thresholds dict); refuses a feature list that differs from FEATURE_NAMES."""
    model_dir = Path(model_dir) if model_dir is not None else get_config().results_path / "models"
    names = json.loads((model_dir / FEATURES_FILE).read_text())
    if names != FEATURE_NAMES:
        raise ValueError(f"{model_dir / FEATURES_FILE} does not match engine.features.FEATURE_NAMES; "
                         "retrain with `python -m ml.run_all`")
    thresholds = json.loads((model_dir / THRESHOLDS_FILE).read_text())
    model = joblib.load(model_dir / MODEL_FILE)
    return model, names, thresholds
