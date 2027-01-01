"""Typed records returned by every ``CloudAdapter`` (AC-4.2).

All datetimes are **naive UTC** (adapters strip AWS's tzinfo after converting to UTC),
so they compare directly with the database columns and ``ml.data`` timestamps.
Units follow ``ml/data.py``: CPU and memory in %, network and disk in KB/s.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Instance:
    instance_id: str
    instance_type: str
    state: str                                  # pending | running | stopping | stopped | ...
    launch_time: Optional[dt.datetime]
    region: str
    availability_zone: Optional[str] = None
    tags: dict[str, str] = field(default_factory=dict)
    vcpu: Optional[int] = None                  # filled from instance_type_specs (boto3) / the trace (simulated)
    memory_gb: Optional[float] = None
    platform: str = "Linux/UNIX"

    @property
    def name(self) -> Optional[str]:
        return self.tags.get("Name")


@dataclass
class Volume:
    volume_id: str
    volume_type: str                            # gp2 | gp3 | io1 | ...
    size_gb: int
    state: str                                  # available (= unattached) | in-use | ...
    create_time: Optional[dt.datetime]
    region: str
    availability_zone: Optional[str] = None
    attached_instance_id: Optional[str] = None
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def unattached(self) -> bool:
        return self.state == "available"


@dataclass
class Address:
    allocation_id: str
    public_ip: str
    region: str
    association_id: Optional[str] = None
    instance_id: Optional[str] = None
    domain: str = "vpc"
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def associated(self) -> bool:
        return self.association_id is not None


@dataclass
class DbInstance:
    db_instance_id: str
    db_instance_class: str
    engine: str
    status: str
    region: str
    allocated_storage_gb: Optional[int] = None
    create_time: Optional[dt.datetime] = None
    multi_az: bool = False
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class InstanceTypeSpec:
    instance_type: str
    vcpu: int
    memory_gb: float

    @property
    def family(self) -> str:
        return self.instance_type.split(".", 1)[0]


@dataclass(frozen=True)
class MetricRow:
    """One 5-minute sample. ``mem_pct`` is None when no memory agent reports (AC-4.5)."""
    resource_id: str
    timestamp: dt.datetime
    cpu_avg: Optional[float]
    cpu_max: Optional[float]
    mem_pct: Optional[float]
    net_kbps: Optional[float]                   # received + transmitted
    disk_kbps: Optional[float]                  # read + write


@dataclass
class ActionResult:
    """Outcome of an action method.

    ``dry_run=True, ok=True`` means "allowed" (AWS ``DryRunOperation``); nothing changed.
    ``ok=False`` carries the AWS-style ``error_code`` (e.g. ``UnauthorizedOperation``,
    ``IncorrectInstanceState``) and nothing changed. ``details`` holds action-specific
    values such as ``snapshot_id`` or ``previous_type``.
    """
    action: str
    resource_id: str
    dry_run: bool
    ok: bool
    message: str = ""
    error_code: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)


def to_naive_utc(t: dt.datetime | None) -> dt.datetime | None:
    """tz-aware -> naive UTC; naive values are assumed to be UTC already."""
    if t is None or t.tzinfo is None:
        return t
    return t.astimezone(dt.timezone.utc).replace(tzinfo=None)
