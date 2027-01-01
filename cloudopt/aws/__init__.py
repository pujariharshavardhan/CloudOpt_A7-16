"""Cloud adapters behind one interface (AC-4.2).

    from cloudopt.aws import get_adapter
    adapter = get_adapter()            # config.aws.adapter: "simulated" (default) | "boto3"
                                       # boto3 + config.aws.endpoint_url -> LocalStack / moto server
"""
from __future__ import annotations

from typing import Any

from cloudopt.aws.base import CloudAdapter
from cloudopt.aws.types import (ActionResult, Address, DbInstance, Instance, InstanceTypeSpec,
                                MetricRow, Volume)
from cloudopt.config import Config, get_config

__all__ = ["CloudAdapter", "get_adapter", "ActionResult", "Address", "DbInstance", "Instance",
           "InstanceTypeSpec", "MetricRow", "Volume"]


def get_adapter(config: Config | None = None, **kwargs: Any) -> CloudAdapter:
    """Build the adapter named by ``config.aws.adapter``; ``kwargs`` go to its constructor
    (e.g. ``start=date(2026, 11, 19)`` for the simulated clock, ``session=`` for boto3)."""
    cfg = config or get_config()
    mode = cfg.aws.adapter
    tag = (cfg.aws.protected_tag.key, cfg.aws.protected_tag.value)
    if mode == "simulated":
        from cloudopt.aws.simulated import SimulatedAdapter
        kwargs.setdefault("seed", cfg.split.seed)
        return SimulatedAdapter(region=cfg.aws.region, protected_tag=tag, **kwargs)
    if mode == "boto3":
        from cloudopt.aws.boto3_adapter import Boto3Adapter
        endpoint = cfg.aws.endpoint_url or None
        kwargs.setdefault("endpoint_url", endpoint)
        if kwargs["endpoint_url"]:                 # emulator: chunk metric reads (see boto3_adapter)
            kwargs.setdefault("metric_chunk_hours", 1.0)
        return Boto3Adapter(region=cfg.aws.region, **kwargs)
    raise ValueError(f"unknown adapter mode {mode!r}")
