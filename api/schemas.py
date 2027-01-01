"""Pydantic response / request models of the CloudOpt REST API (AC-6.2).

Every model allows extra keys so the service layer can add fields without breaking
the contract; the documented fields are the ones the dashboard relies on.

Money (decision F24): the database stores US dollars; every amount in a response is in the
**display currency** named by the response's ``currency`` field (``"INR"`` by default, ``"USD"``
when ``display.currency`` is USD), with ``symbol`` and the configured ``usd_to_inr`` rate. The
conversion happens once, in ``api/money.py``. ``/api/model`` serves the study's Table D in USD
as computed plus ``<column>_inr`` twins.
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class _Money(_Out):
    """Mixin: the display currency of the amounts in this object."""
    currency: str = Field(..., description="display currency of every amount here: INR (default) or USD",
                          examples=["INR"])
    symbol: str = Field(..., description="currency symbol for display", examples=["\u20b9"])
    usd_to_inr: float = Field(..., description="configured rupees per US dollar (approximate placeholder; "
                                               "applied only when currency is INR)", examples=[88.0])


# ---------------------------------------------------------------------------- requests

class ByBody(BaseModel):
    """Who approves / rejects / executes / undoes (free text, no auth -- spec §2)."""
    by: str = Field("admin", min_length=1, max_length=128, examples=["Ram"])


# ---------------------------------------------------------------------------- errors

class ErrorOut(_Out):
    ok: bool = False
    code: str
    message: str


# ---------------------------------------------------------------------------- health

class HealthOut(_Out):
    status: str
    clock: str
    simulated: bool
    adapter: str
    db_backend: str
    dashboard_built: bool


# ---------------------------------------------------------------------------- summary

class CostPoint(_Out):
    """One day of ``cost_history``, monthly-equivalent amounts in the display currency."""
    day: str
    total_cost: float
    waste_cost: float
    potential_saving: float
    realised_saving: float


class SummaryOut(_Money):
    """Amounts (``monthly_cost`` ... ``executed_monthly_saving``, ``cost_history``) are in ``currency``."""
    as_of: str
    clock: str
    simulated: bool
    monthly_cost: float
    waste_cost: float
    potential_saving: float
    realised_saving: float
    executed_monthly_saving: float
    resource_counts: dict[str, int]
    state_counts: dict[str, int]
    predicted_state_counts: dict[str, int]
    open_recommendations: int
    actionable_recommendations: int
    latest_run_date: Optional[str]
    last_runs: dict[str, Optional[str]]
    cost_history: list[CostPoint]


# ---------------------------------------------------------------------------- resources

class ResourceOut(_Money):
    """``hourly_price``, ``monthly_cost``, ``waste_cost`` and the recommendation's saving are in ``currency``."""
    id: str
    type: str
    name: Optional[str]
    instance_type: Optional[str]
    vcpu: Optional[int]
    memory_gb: Optional[float]
    size_gb: Optional[float]
    state: Optional[str]
    region: Optional[str]
    availability_zone: Optional[str]
    tags: dict[str, Any]
    protected: bool
    has_memory_agent: Optional[bool]
    hourly_price: Optional[float]
    monthly_cost: float
    waste_fraction: float
    waste_cost: float
    current_state: Optional[str]
    predicted_state: Optional[str]
    confidence: Optional[float]
    probabilities: Optional[dict[str, float]]
    n_valid_days: Optional[int]
    prediction_run_date: Optional[str]
    cpu_avg_7d: Optional[float]
    cpu_max_7d: Optional[float]
    mem_avg_7d: Optional[float]
    net_avg_7d: Optional[float]
    recommendation: Optional[dict[str, Any]]
    flags: list[str]


class PredictionPoint(_Out):
    run_date: str
    current_state: Optional[str]
    predicted_state: str
    confidence: Optional[float]


class ResourceDetailOut(ResourceOut):
    predictions: list[PredictionPoint]
    recommendations: list[dict[str, Any]]
    daily: list[dict[str, Any]]


class MetricPoint(_Out):
    t: str
    cpu_avg: Optional[float]
    cpu_max: Optional[float]
    mem_pct: Optional[float]
    net_kbps: Optional[float]
    disk_kbps: Optional[float]


class MetricsOut(_Out):
    resource_id: str
    start: str
    end: str
    resolution: str
    points: list[MetricPoint]


# ---------------------------------------------------------------------------- recommendations / actions

class RecommendationOut(_Money):
    """``est_monthly_saving`` is in ``currency``."""
    id: int
    resource_id: str
    action: str
    target_instance_type: Optional[str]
    est_monthly_saving: float
    confidence: Optional[float]
    risk: Optional[str]
    status: str
    reason: Optional[str]
    decided_by: Optional[str]
    decided_at: Optional[str]
    executed_at: Optional[str]
    executable: bool
    resource_name: Optional[str] = None
    resource_type: Optional[str] = None
    instance_type: Optional[str] = None
    protected: bool = False


class DecisionOut(_Money):
    ok: bool
    recommendation: RecommendationOut


class ActionOut(_Money):
    """``est_monthly_saving`` (and a kept ``previous_state.hourly_price``) are in ``currency``."""
    id: int
    recommendation_id: Optional[int]
    resource_id: str
    action: str
    executed_by: Optional[str]
    executed_at: Optional[str]
    dry_run_ok: Optional[bool]
    previous_state: Optional[dict[str, Any]]
    result: str
    message: Optional[str]
    undo_info: Optional[dict[str, Any]]
    undo_supported: bool
    undone_at: Optional[str]
    undone_by: Optional[str]
    approved_by: Optional[str] = None
    est_monthly_saving: Optional[float] = None


class ExecuteOut(_Money):
    ok: bool
    action: ActionOut
    recommendation: RecommendationOut


class UndoOut(_Money):
    ok: bool
    action: ActionOut


# ---------------------------------------------------------------------------- jobs / model

class JobOut(_Out):
    job: str
    clock: str
    result: dict[str, Any]


class ModelOut(_Out):
    """Tables D / D_by_week: USD as computed by the study, plus ``bill_inr``, ``oracle_waste_inr``,
    ``claimed_savings_inr``, ``correct_savings_inr`` at ``money.usd_to_inr``."""
    tables: dict[str, list[dict[str, Any]]]
    money: dict[str, Any]
    per_class: list[dict[str, Any]]
    feature_importance: list[dict[str, Any]]
    model_choice: dict[str, Any]
    thresholds: dict[str, Any]
    data_summary: dict[str, Any]
    interpretation: list[str]
    interpretation_markdown: str
    figures: dict[str, str]
