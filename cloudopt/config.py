"""Typed configuration for CloudOpt (AC-0.2).

``config.yaml`` at the project root is the single source of every tunable value.
Environment variables override it: ``CLOUDOPT_<SECTION>__<KEY>=value`` (double
underscore between levels, case-insensitive), values parsed as YAML scalars.
``CLOUDOPT_CONFIG`` points at a different YAML file.

    from cloudopt.config import get_config
    cfg = get_config()
    cfg.thresholds.idle_cpu_pct   # 5.0
"""
from __future__ import annotations

import datetime as dt
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Mapping, Optional

import yaml
from pydantic import BaseModel, ConfigDict, PositiveFloat, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"
ENV_PREFIX = "CLOUDOPT_"


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Thresholds(_Section):
    idle_cpu_pct: float
    idle_net_kbps: float
    under_cpu_pct: float
    under_mem_pct: float
    under_min_cores: int


class Windows(_Section):
    history_days: int
    future_days: int
    min_valid_history_days: int
    min_valid_future_days: int
    min_samples_per_day: int


class ModelCfg(_Section):
    tau: float


class Cost(_Section):
    price_per_vcpu_hour: float
    hours_per_month: int


class Display(_Section):
    """Display currency (decision F24). Storage, engine and study stay in USD; amounts are
    converted at the presentation boundary only (``cloudopt/money.py``, ``api/money.py``).
    The defaults equal config.yaml: ``usd_to_inr`` is an approximate placeholder assumed on
    2026-11-19, to be set to the current rate before the review."""
    currency: Literal["INR", "USD"] = "INR"
    usd_to_inr: PositiveFloat = 88.0

    @field_validator("currency", mode="before")
    @classmethod
    def _upper(cls, v):
        return v.upper() if isinstance(v, str) else v


class Split(_Section):
    seed: int
    test_fraction: float
    train_cutoff: dt.date
    test_start: dt.date
    cost_weeks: list[dt.date]


class ProtectedTag(_Section):
    key: str
    value: str


class Aws(_Section):
    region: str
    adapter: Literal["simulated", "boto3"]
    protected_tag: ProtectedTag
    # AWS-compatible endpoint for the boto3 adapter (LocalStack / moto server), e.g.
    # http://localhost:4566. None = real AWS. See docs/LOCALSTACK.md.
    endpoint_url: Optional[str] = None


class Db(_Section):
    url: str


class Schedule(_Section):
    collect_interval_minutes: int
    analyse_time: str


class Data(_Section):
    repo_url: str
    months: list[str]
    files_per_month: int
    data_dir: Path
    results_dir: Path


class Config(_Section):
    thresholds: Thresholds
    windows: Windows
    model: ModelCfg
    cost: Cost
    split: Split
    aws: Aws
    db: Db
    schedule: Schedule
    data: Data
    display: Display = Display()

    def path(self, p: Path | str) -> Path:
        """Resolve a configured relative path against the project root."""
        p = Path(p)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def data_path(self) -> Path:
        return self.path(self.data.data_dir)

    @property
    def results_path(self) -> Path:
        return self.path(self.data.results_dir)


def _apply_env(raw: dict, env: Mapping[str, str]) -> dict:
    for name, value in env.items():
        if not name.upper().startswith(ENV_PREFIX) or name.upper() == ENV_PREFIX + "CONFIG":
            continue
        keys = [k.lower() for k in name[len(ENV_PREFIX):].split("__") if k]
        if not keys:
            continue
        node = raw
        for k in keys[:-1]:
            node = node.setdefault(k, {})
            if not isinstance(node, dict):
                raise ValueError(f"{name}: '{k}' is not a section")
        node[keys[-1]] = yaml.safe_load(value) if value != "" else ""
    return raw


def load_config(path: str | Path | None = None, env: Mapping[str, str] | None = None) -> Config:
    """Load ``config.yaml`` (or ``path``) and apply ``CLOUDOPT_*`` overrides."""
    env = os.environ if env is None else env
    path = Path(path or env.get(ENV_PREFIX + "CONFIG") or DEFAULT_CONFIG_PATH)
    with open(path, encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f) or {}
    return Config.model_validate(_apply_env(raw, env))


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Process-wide cached config (call ``get_config.cache_clear()`` after changing env)."""
    return load_config()
