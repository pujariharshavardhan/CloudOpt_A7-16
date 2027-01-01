"""SQLAlchemy 2.x models for the seven platform tables (Guide §9.4, AC-4.1).

    resources        one row per cloud resource (EC2 instance, EBS volume, Elastic IP, RDS)
    metrics          5-minute samples per resource, unique (resource_id, timestamp)
    daily_features   one row per resource per UTC day, the ``ml.data.daily_rows`` columns,
                     unique (resource_id, day)
    predictions      one row per resource per analysis run_date
    recommendations  suggested actions; ``status`` constrained to
                     open | approved | rejected | done | failed | undone
    actions_log      every executed action with previous state and undo info
    cost_history     one row per day: total cost, waste, potential and realised savings

Conventions
* Timestamps are naive UTC ``DateTime`` (the adapters convert AWS's tz-aware values),
  days are ``Date``.
* Units follow ``ml/data.py``: CPU and memory in %, network and disk in KB/s, money in USD.
* ``daily_features`` stores the values exactly as ``ml.data.daily_rows`` returns them
  (raw KB/s, before ``prepare_daily``'s log1p); the engine applies ``prepare_daily``
  when it builds features, so the same functions run in the study and the platform.
* Enumerated columns use ``native_enum=False`` + a CHECK constraint, so they behave the
  same on SQLite and PostgreSQL (F17).
"""
from __future__ import annotations

import datetime as dt
import enum
from typing import Any, Optional

from sqlalchemy import (JSON, Boolean, CheckConstraint, Date, DateTime, Enum, Float,
                        ForeignKey, Integer, String, Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> dt.datetime:
    """Naive UTC now (all DateTime columns are naive UTC)."""
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    """String enum stored by value, enforced by a CHECK constraint (portable)."""
    return Enum(cls, name=name, native_enum=False, create_constraint=True,
                validate_strings=True, length=24,
                values_callable=lambda e: [m.value for m in e])


class ResourceType(str, enum.Enum):
    EC2 = "ec2"
    EBS = "ebs"
    EIP = "eip"
    RDS = "rds"


class StateClass(str, enum.Enum):
    """Current / predicted state of a resource (A3 classes + 'collecting')."""
    IDLE = "idle"
    UNDERUTILIZED = "underutilized"
    ACTIVE = "active"
    COLLECTING = "collecting"


class ActionType(str, enum.Enum):
    STOP_INSTANCE = "stop_instance"
    SCHEDULE_SHUTDOWN = "schedule_shutdown"
    RIGHTSIZE = "rightsize"
    SNAPSHOT_DELETE = "snapshot_delete"
    RELEASE_ADDRESS = "release_address"
    MONITOR = "monitor"


class RecommendationStatus(str, enum.Enum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"
    DONE = "done"
    FAILED = "failed"
    UNDONE = "undone"


class Risk(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Resource(Base):
    __tablename__ = "resources"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)       # i-..., vol-..., eipalloc-..., db id
    type: Mapped[ResourceType] = mapped_column(_enum(ResourceType, "resource_type"))
    name: Mapped[Optional[str]] = mapped_column(String(255))
    instance_type: Mapped[Optional[str]] = mapped_column(String(32))     # EC2 type / RDS class / EBS volume type
    vcpu: Mapped[Optional[int]] = mapped_column(Integer)
    memory_gb: Mapped[Optional[float]] = mapped_column(Float)
    size_gb: Mapped[Optional[float]] = mapped_column(Float)              # EBS / RDS storage
    state: Mapped[Optional[str]] = mapped_column(String(32))             # running, stopped, available, in-use, ...
    launch_time: Mapped[Optional[dt.datetime]] = mapped_column(DateTime)  # launch / create time
    region: Mapped[Optional[str]] = mapped_column(String(32))
    availability_zone: Mapped[Optional[str]] = mapped_column(String(32))
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    attached_to: Mapped[Optional[str]] = mapped_column(String(64))       # volume -> instance, EIP -> instance
    public_ip: Mapped[Optional[str]] = mapped_column(String(64))
    hourly_price: Mapped[Optional[float]] = mapped_column(Float)          # USD/h (cached Pricing API / bundled table)
    gb_month_price: Mapped[Optional[float]] = mapped_column(Float)        # USD per GB-month (EBS)
    has_memory_agent: Mapped[Optional[bool]] = mapped_column(Boolean)     # AC-4.5 "no memory agent" flag
    protected: Mapped[bool] = mapped_column(Boolean, default=False)       # carries the protected tag
    first_seen: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    metrics: Mapped[list["Metric"]] = relationship(back_populates="resource", cascade="all, delete-orphan",
                                                   passive_deletes=True)


class Metric(Base):
    __tablename__ = "metrics"
    __table_args__ = (UniqueConstraint("resource_id", "timestamp", name="uq_metrics_resource_ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    timestamp: Mapped[dt.datetime] = mapped_column(DateTime, index=True)
    cpu_avg: Mapped[Optional[float]] = mapped_column(Float)     # %
    cpu_max: Mapped[Optional[float]] = mapped_column(Float)     # %
    mem_pct: Mapped[Optional[float]] = mapped_column(Float)     # %, NULL when no memory agent (AC-4.5)
    net_kbps: Mapped[Optional[float]] = mapped_column(Float)    # KB/s, rx + tx
    disk_kbps: Mapped[Optional[float]] = mapped_column(Float)   # KB/s, read + write

    resource: Mapped[Resource] = relationship(back_populates="metrics")


class DailyFeature(Base):
    __tablename__ = "daily_features"
    __table_args__ = (UniqueConstraint("resource_id", "day", name="uq_daily_resource_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    day: Mapped[dt.date] = mapped_column(Date, index=True)
    # The 11 metrics of ml.data.METRICS, same names and order, then the extras.
    cpu_mean: Mapped[Optional[float]] = mapped_column(Float)
    cpu_p95: Mapped[Optional[float]] = mapped_column(Float)
    cpu_max: Mapped[Optional[float]] = mapped_column(Float)
    cpu_std: Mapped[Optional[float]] = mapped_column(Float)
    mem_mean: Mapped[Optional[float]] = mapped_column(Float)
    mem_max: Mapped[Optional[float]] = mapped_column(Float)
    net_mean: Mapped[Optional[float]] = mapped_column(Float)
    net_p95: Mapped[Optional[float]] = mapped_column(Float)
    disk_mean: Mapped[Optional[float]] = mapped_column(Float)
    disk_p95: Mapped[Optional[float]] = mapped_column(Float)
    busy_frac: Mapped[Optional[float]] = mapped_column(Float)
    n_samples: Mapped[int] = mapped_column(Integer, default=0)
    cores: Mapped[Optional[float]] = mapped_column(Float)
    mem_gb: Mapped[Optional[float]] = mapped_column(Float)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (UniqueConstraint("resource_id", "run_date", name="uq_predictions_resource_run"),
                      CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
                                      name="ck_predictions_confidence"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    run_date: Mapped[dt.date] = mapped_column(Date, index=True)
    current_state: Mapped[Optional[StateClass]] = mapped_column(_enum(StateClass, "current_state"))
    predicted_state: Mapped[StateClass] = mapped_column(_enum(StateClass, "predicted_state"))
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    probabilities: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON)   # {"idle": p, ...}
    n_valid_days: Mapped[Optional[int]] = mapped_column(Integer)
    model_version: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    prediction_id: Mapped[Optional[int]] = mapped_column(ForeignKey("predictions.id", ondelete="SET NULL"))
    action: Mapped[ActionType] = mapped_column(_enum(ActionType, "action_type"))
    target_instance_type: Mapped[Optional[str]] = mapped_column(String(32))   # rightsize target
    est_monthly_saving: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    risk: Mapped[Optional[Risk]] = mapped_column(_enum(Risk, "risk"))
    status: Mapped[RecommendationStatus] = mapped_column(_enum(RecommendationStatus, "recommendation_status"),
                                                         default=RecommendationStatus.OPEN, index=True)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    decided_by: Mapped[Optional[str]] = mapped_column(String(128))
    decided_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime)
    executed_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ActionLog(Base):
    __tablename__ = "actions_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recommendation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("recommendations.id", ondelete="SET NULL"),
                                                             index=True)
    resource_id: Mapped[str] = mapped_column(String(64), index=True)   # kept even if the resource row goes
    action: Mapped[str] = mapped_column(String(32))
    executed_by: Mapped[Optional[str]] = mapped_column(String(128))
    executed_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    dry_run_ok: Mapped[Optional[bool]] = mapped_column(Boolean)
    previous_state: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON)
    result: Mapped[str] = mapped_column(String(32))                     # success | failed | dry_run_failed | ...
    message: Mapped[Optional[str]] = mapped_column(Text)
    undo_info: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON)
    undone_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime)
    undone_by: Mapped[Optional[str]] = mapped_column(String(128))


class CostHistory(Base):
    __tablename__ = "cost_history"
    __table_args__ = (UniqueConstraint("day", name="uq_cost_history_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day: Mapped[dt.date] = mapped_column(Date, index=True)
    total_cost: Mapped[float] = mapped_column(Float, default=0.0)          # monthly-equivalent USD
    waste_cost: Mapped[float] = mapped_column(Float, default=0.0)
    potential_saving: Mapped[float] = mapped_column(Float, default=0.0)   # open recommendations
    realised_saving: Mapped[float] = mapped_column(Float, default=0.0)    # done recommendations, pro-rated
    details: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON)       # per-type breakdown
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


TABLES = ["resources", "metrics", "daily_features", "predictions", "recommendations",
          "actions_log", "cost_history"]
