"""Daily analysis (AC-5.2, F14): metrics -> daily rows -> features -> rule label + model.

    from engine.analyse import run
    result = run(session, bundle, as_of=date(2026, 11, 19))   # caller commits

For every **running EC2** resource, with ``t = as_of`` 00:00 UTC:

1. its samples in ``[t - 14 days, t)`` are read from ``metrics`` into the column layout of
   ``ml.data.load_vm`` (``cpu_pct = cpu_avg``, ``net``, ``disk`` in KB/s, ``cores`` and
   ``mem_cap_kb`` from the resource row) and aggregated with **``ml.data.daily_rows``**;
   the raw rows are upserted into ``daily_features``;
2. **``ml.data.prepare_daily``** drops days with < 200 samples and applies log1p, exactly as
   the study's ``daily.csv``;
3. with fewer than ``windows.min_valid_history_days`` (12) valid days the prediction is
   ``collecting`` (``current_state`` is still the rule label when the last 7 days have data);
   otherwise **``engine.features.build_features``** gives the 71 features (``cores`` /
   ``mem_gb`` of the last valid history day, as ``ml.features.vm_windows`` does),
   ``current_state = label_window`` on the last 7 history days (the ``rule_label`` feature)
   and the model's top class and its probability are the prediction.

A missing memory agent (``mem_pct`` NULL) gives NaN memory features; the model pipeline's
median imputer fills them (AC-4.5). Unattached volumes and unassociated Elastic IPs get
``current_state = predicted_state = idle`` with confidence 1.0, no model (F14). One
``predictions`` row per resource per ``run_date`` (re-running the same day updates it).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from cloudopt.config import Config, get_config
from db.models import DailyFeature, Metric, Prediction, Resource, ResourceType, StateClass
from engine.features import FEATURE_NAMES, build_features
from engine.model import CLASS_STATE, ModelBundle
from engine.rules import label_window
from ml.data import DAILY_COLUMNS, METRICS, daily_rows, prepare_daily

GIB_KB = 1024.0 ** 2


@dataclass
class ResourceAnalysis:
    resource_id: str
    resource_type: str
    current_state: Optional[str]
    predicted_state: str
    confidence: Optional[float]
    n_valid_days: Optional[int] = None
    probabilities: Optional[dict[str, float]] = None
    features: Optional[pd.Series] = None          # the 71-feature row (EC2 with >= 12 valid days)
    prediction_id: Optional[int] = None

    def as_dict(self) -> dict[str, Any]:
        return {"resource_id": self.resource_id, "resource_type": self.resource_type,
                "current_state": self.current_state, "predicted_state": self.predicted_state,
                "confidence": self.confidence, "n_valid_days": self.n_valid_days,
                "probabilities": self.probabilities, "prediction_id": self.prediction_id}


@dataclass
class AnalysisResult:
    run_date: dt.date
    rows: list[ResourceAnalysis] = field(default_factory=list)

    def by_id(self, rid: str) -> ResourceAnalysis:
        return next(r for r in self.rows if r.resource_id == rid)

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for r in self.rows:
            counts[r.predicted_state] = counts.get(r.predicted_state, 0) + 1
        return {"run_date": self.run_date.isoformat(), "n_predictions": len(self.rows),
                "predicted_state_counts": counts, "predictions": [r.as_dict() for r in self.rows]}


# ---------------------------------------------------------------------------- daily rows

def metrics_frame(session: Session, resource: Resource, start: dt.datetime, end: dt.datetime) -> pd.DataFrame:
    """Samples of one resource in ``[start, end)`` in the ``ml.data.load_vm`` column layout."""
    rows = session.execute(select(Metric.timestamp, Metric.cpu_avg, Metric.mem_pct, Metric.net_kbps,
                                  Metric.disk_kbps)
                           .where(Metric.resource_id == resource.id, Metric.timestamp >= start,
                                  Metric.timestamp < end).order_by(Metric.timestamp)).all()
    df = pd.DataFrame(rows, columns=["ts", "cpu_pct", "mem_pct", "net", "disk"])
    df["ts"] = pd.to_datetime(df["ts"])
    for c in ["cpu_pct", "mem_pct", "net", "disk"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)     # NULL -> NaN
    df["cores"] = float(resource.vcpu) if resource.vcpu is not None else np.nan
    df["mem_cap_kb"] = float(resource.memory_gb) * GIB_KB if resource.memory_gb is not None else np.nan
    return df


def rebuild_daily(session: Session, resource: Resource, t: dt.datetime, days: int) -> pd.DataFrame:
    """``daily_rows`` for the ``days`` calendar days before ``t``; upserted into ``daily_features``."""
    df = metrics_frame(session, resource, t - dt.timedelta(days=days), t)
    if df.empty:
        return pd.DataFrame(columns=DAILY_COLUMNS, index=pd.DatetimeIndex([], name="day"))
    daily = daily_rows(df)
    existing = {f.day: f for f in session.scalars(select(DailyFeature).where(
        DailyFeature.resource_id == resource.id, DailyFeature.day.in_([d.date() for d in daily.index])))}
    for day, row in daily.iterrows():
        vals = {c: (None if pd.isna(row[c]) else float(row[c])) for c in DAILY_COLUMNS}
        vals["n_samples"] = int(row["n_samples"])
        f = existing.get(day.date())
        if f is None:
            session.add(DailyFeature(resource_id=resource.id, day=day.date(), **vals))
        else:
            for k, v in vals.items():
                setattr(f, k, v)
    return daily


# ---------------------------------------------------------------------------- analysis

def _state(s: Optional[str]) -> Optional[StateClass]:
    return None if s is None else StateClass(s)


def _upsert_prediction(session: Session, rid: str, run_date: dt.date, **values) -> Prediction:
    p = session.scalar(select(Prediction).where(Prediction.resource_id == rid, Prediction.run_date == run_date))
    if p is None:
        p = Prediction(resource_id=rid, run_date=run_date, **values)
        session.add(p)
    else:
        for k, v in values.items():
            setattr(p, k, v)
    return p


def instance_features(session: Session, resource: Resource, t: dt.datetime,
                      cfg: Config | None = None) -> tuple[pd.DataFrame, Optional[pd.Series], Optional[int]]:
    """(prepared daily rows, feature row or None if < 12 valid days, rule label or None)."""
    cfg = cfg or get_config()
    w = cfg.windows
    daily = rebuild_daily(session, resource, t, w.history_days)
    prepared = prepare_daily(daily) if len(daily) else daily
    last7 = prepared[prepared.index >= t - dt.timedelta(days=7)] if len(prepared) else prepared
    rule = label_window(last7, float(last7["cores"].iloc[-1]), cfg.thresholds) if len(last7) else None
    if len(prepared) < w.min_valid_history_days:
        return prepared, None, rule
    last = prepared.iloc[-1]                             # last valid history day (ml.features.vm_windows)
    feats = build_features(prepared, float(last["cores"]), float(last["mem_gb"]), t, cfg.thresholds)
    return prepared, feats, rule


def run(db: Session, model_bundle: ModelBundle, as_of: dt.date, cfg: Config | None = None) -> AnalysisResult:
    """Analyse every running EC2 instance, unattached volume and unassociated EIP for ``as_of``."""
    cfg = cfg or get_config()
    t = dt.datetime.combine(as_of, dt.time())
    result = AnalysisResult(run_date=as_of)
    preds: list[Prediction] = []                         # parallel to result.rows
    resources = list(db.scalars(select(Resource).order_by(Resource.id)))

    pending: list[tuple[Resource, pd.Series, int]] = []
    for r in resources:
        if r.type != ResourceType.EC2 or r.state != "running":
            continue
        prepared, feats, rule = instance_features(db, r, t, cfg)
        if feats is None:
            cur = CLASS_STATE[rule] if rule is not None else None
            p = _upsert_prediction(db, r.id, as_of, current_state=_state(cur), predicted_state=StateClass.COLLECTING,
                                   confidence=None, probabilities=None, n_valid_days=len(prepared),
                                   model_version=None)
            result.rows.append(ResourceAnalysis(r.id, r.type.value, cur, "collecting", None, len(prepared)))
            preds.append(p)
        else:
            pending.append((r, feats, len(prepared)))

    if pending:
        X = pd.DataFrame([f for _, f, _ in pending], columns=FEATURE_NAMES)
        cls, conf, proba = model_bundle.predict(X)
        for (r, feats, n_valid), c, pmax, prow in zip(pending, cls, conf, proba):
            cur = CLASS_STATE[int(feats["rule_label"])] if not np.isnan(feats["rule_label"]) else None
            probs = {CLASS_STATE[k]: float(prow[k]) for k in range(len(prow))}
            pred = CLASS_STATE[int(c)]
            p = _upsert_prediction(db, r.id, as_of, current_state=_state(cur), predicted_state=StateClass(pred),
                                   confidence=float(pmax), probabilities=probs, n_valid_days=n_valid,
                                   model_version=model_bundle.version)
            result.rows.append(ResourceAnalysis(r.id, r.type.value, cur, pred, float(pmax), n_valid, probs,
                                                features=feats))
            preds.append(p)

    for r in resources:
        idle = ((r.type == ResourceType.EBS and r.state == "available")
                or (r.type == ResourceType.EIP and r.state == "unassociated"))
        if not idle:
            continue
        p = _upsert_prediction(db, r.id, as_of, current_state=StateClass.IDLE, predicted_state=StateClass.IDLE,
                               confidence=1.0, probabilities=None, n_valid_days=None, model_version="no-model")
        result.rows.append(ResourceAnalysis(r.id, r.type.value, "idle", "idle", 1.0))
        preds.append(p)

    db.flush()
    for row, p in zip(result.rows, preds):
        row.prediction_id = p.id
    return result
