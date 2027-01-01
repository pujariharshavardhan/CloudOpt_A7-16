"""Bundled catalogue: instance-type ladder (``type_ladder.json``) and price table
(``prices_us_east_1.json``). Used by the simulated adapter and by the Phase 5
recommendation / cost code.

    type_for_vm(cores=4, mem_gb=15.93)   -> "m5.xlarge"
    next_smaller("m5.xlarge")            -> "m5.large"    (None at the bottom of a family)
    bundled_hourly_price("t3.large")     -> 0.0832
    bundled_volume_gb_month_price("gp3") -> 0.08
    eip_idle_hourly()                    -> 0.005
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
LADDER_PATH = HERE / "type_ladder.json"
PRICES_PATH = HERE / "prices_us_east_1.json"


@lru_cache(maxsize=None)
def load_type_ladder() -> dict:
    return json.loads(LADDER_PATH.read_text())


@lru_cache(maxsize=None)
def load_prices() -> dict:
    return json.loads(PRICES_PATH.read_text())


def family_of(instance_type: str) -> str:
    return instance_type.split(".", 1)[0]


def type_spec(instance_type: str) -> Optional[dict]:
    """``{"vcpu": int, "memory_gb": float}`` or None."""
    return load_type_ladder()["specs"].get(instance_type)


def type_for_vm(cores: float, mem_gb: float) -> str:
    """EC2 type for a VM shape: first type in ``mapping.order`` that fits (see the JSON)."""
    lad = load_type_ladder()
    tol = lad["mapping"]["memory_tolerance"]
    order = lad["mapping"]["order"]
    for t in order:
        s = lad["specs"][t]
        if s["vcpu"] >= cores and s["memory_gb"] >= tol * mem_gb:
            return t
    return order[-1]


def next_smaller(instance_type: str) -> Optional[str]:
    """Next smaller size in the same family, or None (bottom of the family / unknown type)."""
    sizes = load_type_ladder()["families"].get(family_of(instance_type), [])
    if instance_type not in sizes:
        return None
    i = sizes.index(instance_type)
    return sizes[i - 1] if i > 0 else None


def bundled_hourly_price(instance_type: str) -> Optional[float]:
    p = load_prices()
    if instance_type.startswith("db."):
        return p["rds_on_demand_hourly"].get(instance_type)
    return p["ec2_on_demand_linux_hourly"].get(instance_type)


def bundled_volume_gb_month_price(volume_type: str) -> Optional[float]:
    return load_prices()["ebs_gb_month"].get(volume_type)


def eip_idle_hourly() -> float:
    return float(load_prices()["eip_idle_hourly"])


def snapshot_gb_month_price() -> float:
    return float(load_prices()["ebs_snapshot_gb_month"])
