"""The one cloud interface used by the collector, cost module and executor (AC-4.2).

Two implementations: ``SimulatedAdapter`` (offline, Bitbrains replay, default) and
``Boto3Adapter`` (real AWS). Pick one with ``cloudopt.aws.get_adapter(config)``.
"""
from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from typing import Iterable, Optional

from cloudopt.aws.types import (ActionResult, Address, DbInstance, Instance, InstanceTypeSpec,
                                MetricRow, Volume)


class CloudAdapter(ABC):
    """Inventory, metrics, prices and actions for one region.

    Every action takes ``dry_run``: with ``True`` the call only checks that it would be
    allowed (AWS ``DryRun=True``) and changes nothing.
    """

    region: str

    # ---------------------------------------------------------------- inventory
    @abstractmethod
    def list_instances(self) -> list[Instance]:
        """All EC2 instances that are not terminated."""

    @abstractmethod
    def list_volumes(self) -> list[Volume]:
        """All EBS volumes; ``state == 'available'`` means unattached."""

    @abstractmethod
    def list_addresses(self) -> list[Address]:
        """All Elastic IPs; ``association_id is None`` means unused."""

    @abstractmethod
    def list_db_instances(self) -> list[DbInstance]:
        """RDS instances (inventory only, never acted on)."""

    @abstractmethod
    def instance_type_specs(self, types: Iterable[str]) -> dict[str, InstanceTypeSpec]:
        """vCPU and memory per instance type (unknown types are omitted)."""

    # ---------------------------------------------------------------- metrics
    @abstractmethod
    def get_metrics(self, instance_ids: Iterable[str], start: dt.datetime,
                    end: dt.datetime) -> list[MetricRow]:
        """5-minute samples with ``start <= timestamp < end`` (naive UTC), sorted by
        (resource_id, timestamp). CPU/memory in %, network/disk in KB/s."""

    # ---------------------------------------------------------------- prices
    @abstractmethod
    def hourly_price(self, instance_type: str) -> Optional[float]:
        """On-demand Linux USD per hour, None if unknown."""

    @abstractmethod
    def volume_gb_month_price(self, volume_type: str) -> Optional[float]:
        """EBS USD per GB-month, None if unknown."""

    # ---------------------------------------------------------------- actions
    @abstractmethod
    def stop_instance(self, instance_id: str, dry_run: bool = True) -> ActionResult: ...

    @abstractmethod
    def start_instance(self, instance_id: str, dry_run: bool = True) -> ActionResult: ...

    @abstractmethod
    def modify_instance_type(self, instance_id: str, instance_type: str,
                             dry_run: bool = True) -> ActionResult:
        """Change the type of a *stopped* instance (AWS rejects it on a running one)."""

    @abstractmethod
    def create_snapshot(self, volume_id: str, dry_run: bool = True,
                        description: str = "") -> ActionResult:
        """Snapshot a volume; ``details['snapshot_id']`` and ``details['state']`` on success."""

    @abstractmethod
    def delete_volume(self, volume_id: str, dry_run: bool = True) -> ActionResult: ...

    @abstractmethod
    def release_address(self, allocation_id: str, dry_run: bool = True) -> ActionResult: ...

    @abstractmethod
    def create_volume_from_snapshot(self, snapshot_id: str, availability_zone: str,
                                    volume_type: Optional[str] = None,
                                    dry_run: bool = True) -> ActionResult:
        """Restore a snapshot as a new (unattached) volume -- the undo of ``snapshot_delete``
        (AC-5.6). ``details['volume_id']`` is the new volume on success."""
