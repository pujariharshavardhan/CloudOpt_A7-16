"""Model bundle for the live engine (AC-2.3, AC-3.6).

``load_bundle()`` wraps ``ml.save.load_bundle`` -- which refuses a ``feature_names.json``
that differs from ``engine.features.FEATURE_NAMES`` -- and returns a ``ModelBundle`` with
a ``predict(features_df)`` helper giving (class, confidence, probabilities) per row, the
same ``predict_proba`` + ``ml.train.top_proba`` the study uses.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from engine.features import FEATURE_NAMES
from ml.save import load_bundle as _load
from ml.train import top_proba

CLASS_STATE = {0: "idle", 1: "underutilized", 2: "active"}


@dataclass
class ModelBundle:
    model: Any
    feature_names: list[str]
    meta: dict = field(default_factory=dict)        # thresholds.json
    path: Path | None = None

    @property
    def tau(self) -> float:
        return float(self.meta.get("tau", 0.8))

    @property
    def version(self) -> str:
        return f"{self.meta.get('model', 'model')} {self.meta.get('training_date', '')}".strip()

    def predict(self, features: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(class, top probability, full probability matrix) for rows of ``FEATURE_NAMES``."""
        if list(self.feature_names) != FEATURE_NAMES:
            raise ValueError("model feature list differs from engine.features.FEATURE_NAMES")
        proba = self.model.predict_proba(features[FEATURE_NAMES])
        cls, conf = top_proba(proba)
        return cls, conf, proba


def load_bundle(model_dir: str | Path | None = None) -> ModelBundle:
    """Load ``results/models/`` (or ``model_dir``); ``ValueError`` on a feature-list mismatch."""
    model, names, meta = _load(model_dir)
    return ModelBundle(model=model, feature_names=names, meta=meta,
                       path=Path(model_dir) if model_dir else None)
