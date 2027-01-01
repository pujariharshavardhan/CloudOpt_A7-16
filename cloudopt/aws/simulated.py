"""Simulated AWS (AC-4.3, F11): Bitbrains test-split VMs replayed as EC2 instances.

Virtual clock
    The clock starts at ``start`` (default: today 00:00 UTC) and only moves with
    ``advance(days)``. Every instance shares one mapping between trace time and
    simulated time: trace day ``anchor_day`` (2013-09-15) is mapped onto the start day,
    i.e. ``sim = trace + offset`` with ``offset = start_day - anchor_day`` (whole days,
    so UTC calendar days map one to one). The 14 trace days before the anchor
    (2013-09-01 ... 09-14) are therefore the full 14-day history on day one, and the
    remaining ``reserve_days`` = 14 trace days (to 2013-09-29, the end of the trace)
    appear 5 minutes at a time as the clock advances. A sample is visible once its
    simulated timestamp is ``<= now()``; after ``start + 15 days`` no new samples
    arrive. (The spec's literal mapping "last trace day -> today" is ``reserve_days = 0``;
    the default keeps two weeks for fast-forward demos -- see the Phase 4 report.)

Inventory (``sim_fixture.json``, rebuilt with ``python -m cloudopt.aws.simulated --build-fixture``)
    12 instances from the *test* VM ids of seed 42 (``results/split_seed42.json``, else
    the same split computed inline): eligible VMs have a valid day (>= 200 samples)
    on every day 2013-09-01 ... 09-29, constant cores >= 1 and memory capacity > 0;
    each is labelled with ``engine.rules.label_window`` on the 7 history days
    before the anchor (09-08 ... 09-14, the state the demo shows on day one) and the
    first 5 Idle, 3 Underutilized and 4 Active in id order are taken; the next Idle
    VM becomes the 13th instance, tagged ``Environment=production`` (protected).
    Plus 2 unattached gp3/gp2 volumes (created 30 and 2 days before start),
    1 unassociated Elastic IP and 1 RDS instance.

Units follow ``ml/data.py``: ``cpu_avg = cpu_max = cpu_pct`` (one Bitbrains sample per
5 minutes, so the 5-minute max is the sample itself), ``mem_pct`` %, ``net_kbps =
net_rx + net_tx`` and ``disk_kbps = disk_r + disk_w`` in KB/s. ``Instance.vcpu`` /
``memory_gb`` are the trace's ``cores`` / ``mem_gb`` (``ml.data.daily_rows``) on the most
recent complete visible day, so the live engine sees exactly the values the study
uses; ``instance_type`` is the bundled mapping and only drives prices and rightsizing.
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from cloudopt.aws.base import CloudAdapter
from cloudopt.aws.catalog import (bundled_hourly_price, bundled_volume_gb_month_price, type_for_vm,
                                  type_spec)
from cloudopt.aws.types import (ActionResult, Address, DbInstance, Instance, InstanceTypeSpec,
                                MetricRow, Volume, to_naive_utc)
from cloudopt.config import get_config

FIXTURE_PATH = Path(__file__).resolve().parent / "sim_fixture.json"

TRACE_LAST_DAY = "2013-09-29"        # last calendar day of the Bitbrains trace (UTC)
RESERVE_DAYS = 14                    # trace days kept for fast-forward after the start day
CLASS_COUNTS = {"Idle": 5, "Underutilized": 3, "Active": 4}
CLASS_NAMES = {0: "Idle", 1: "Underutilized", 2: "Active"}
AZS = ["us-east-1a", "us-east-1b", "us-east-1c"]
DRY_RUN_MSG = "Request would have succeeded, but DryRun flag is set."


# ============================================================================ fixture

def default_test_vms(seed: int = 42, results_dir: str | Path | None = None) -> list[int]:
    """Test VM ids for ``seed``: ``results/split_seed<seed>.json`` if present, else computed
    inline exactly as ``ml/split.py`` does (ids 1..500, default_rng(seed).permutation,
    first round(0.3 * 500) = 150)."""
    results_dir = Path(results_dir) if results_dir else get_config().results_path
    path = results_dir / f"split_seed{seed}.json"
    if path.exists():
        return sorted(int(v) for v in json.loads(path.read_text())["test_vms"])
    ids = np.arange(1, 501)
    perm = np.random.default_rng(seed).permutation(ids)
    n_test = int(round(get_config().split.test_fraction * len(ids)))
    return sorted(int(v) for v in perm[:n_test])


def _prepared_daily(test_vms: list[int], root: Path | None) -> pd.DataFrame:
    """Prepared daily rows (log1p, >= 200 samples) for the test VMs: from the cached
    ``data/daily.csv`` when present, else computed with the shared ``ml.data`` functions."""
    from ml.data import daily_rows, load_vm, prepare_daily
    cache = get_config().data_path / "daily.csv"
    if root is None and cache.exists():
        d = pd.read_csv(cache, parse_dates=["day"])
        return d[d["vm_id"].isin(test_vms)]
    frames = []
    for v in test_vms:
        x = prepare_daily(daily_rows(load_vm(v, root))).reset_index()
        x.insert(0, "vm_id", v)
        frames.append(x)
    return pd.concat(frames, ignore_index=True)


def build_fixture(test_vms: list[int], daily: pd.DataFrame, trace_last_day: str = TRACE_LAST_DAY,
                  reserve_days: int = RESERVE_DAYS, seed: int = 42) -> dict:
    """Pick the replayed VMs (see module docstring). ``daily`` = prepared daily rows."""
    from engine.rules import label_window
    hist = get_config().windows.history_days
    last = pd.Timestamp(trace_last_day)
    anchor = last - pd.Timedelta(days=reserve_days)
    cal = pd.date_range(anchor - pd.Timedelta(days=hist), last, freq="D")
    label_days = (anchor - pd.Timedelta(days=7), anchor - pd.Timedelta(days=1))

    rows = []
    for v in sorted(test_vms):
        x = daily[daily["vm_id"] == v].copy()
        x["day"] = pd.to_datetime(x["day"])
        x = x.set_index("day")
        if not cal.isin(x.index).all():
            continue
        x = x.loc[cal]
        cores = x["cores"].iloc[-1]
        if x["cores"].nunique() != 1 or cores < 1 or (x["mem_gb"] <= 0).any():
            continue
        lab = label_window(x.loc[label_days[0]:label_days[1]], cores)
        mem_gb = float(x.loc[:anchor - pd.Timedelta(days=1), "mem_gb"].iloc[-1])
        rows.append({"vm_id": int(v), "class": CLASS_NAMES[lab], "cores": int(cores),
                     "mem_gb": round(mem_gb, 4), "instance_type": type_for_vm(cores, mem_gb)})

    chosen, taken = [], {k: 0 for k in CLASS_COUNTS}
    for r in rows:
        if taken[r["class"]] < CLASS_COUNTS[r["class"]]:
            taken[r["class"]] += 1
            chosen.append({**r, "protected": False})
    if taken != CLASS_COUNTS:
        raise RuntimeError(f"not enough eligible test VMs per class: {taken}")
    ids = {r["vm_id"] for r in chosen}
    protected = next(r for r in rows if r["class"] == "Idle" and r["vm_id"] not in ids)
    chosen.append({**protected, "protected": True})
    return {
        "description": "Simulated-AWS inventory (AC-4.3). Generated by "
                       "`python -m cloudopt.aws.simulated --build-fixture`; see the module docstring.",
        "seed": seed,
        "trace_last_day": str(last.date()),
        "reserve_days": reserve_days,
        "anchor_day": str(anchor.date()),
        "label_days": [str(label_days[0].date()), str(label_days[1].date())],
        "n_eligible_test_vms": len(rows),
        "instances": chosen,
        "volumes": [
            {"volume_id": "vol-sim-0001", "volume_type": "gp3", "size_gb": 100, "age_days": 30,
             "name": "old-build-cache"},
            {"volume_id": "vol-sim-0002", "volume_type": "gp2", "size_gb": 50, "age_days": 2,
             "name": "scratch-new"},
        ],
        "addresses": [{"allocation_id": "eipalloc-sim-0001", "public_ip": "203.0.113.10"}],
        "db_instances": [{"db_instance_id": "db-sim-orders", "db_instance_class": "db.t3.medium",
                          "engine": "mysql", "allocated_storage_gb": 20, "age_days": 120}],
    }


def compute_fixture(seed: int = 42, root: str | Path | None = None) -> dict:
    tv = default_test_vms(seed)
    return build_fixture(tv, _prepared_daily(tv, Path(root) if root else None), seed=seed)


@lru_cache(maxsize=1)
def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text())


def aligned_start(day: dt.date | None = None, fixture: dict | None = None) -> dt.date:
    """Latest date <= ``day`` (default: today UTC) on the same weekday as the fixture's anchor
    day, so ``offset`` is a whole number of weeks and replayed weekdays stay weekdays.

    The live engine's ``dow`` feature and the office-hours rule read the *simulated*
    calendar; with a week-aligned offset they see the same weekday as the trace, which is
    what makes the parity test (AC-5.3) exact. The platform uses this as its default start.
    """
    day = day or dt.datetime.now(dt.timezone.utc).date()
    anchor = dt.date.fromisoformat((fixture or load_fixture())["anchor_day"])
    return day - dt.timedelta(days=(day - anchor).days % 7)


# ============================================================================ traces

@lru_cache(maxsize=64)
def _trace(vm_id: int, root: str | None) -> dict[str, np.ndarray]:
    """One VM's samples as numpy arrays (trace time in ns since epoch)."""
    from ml.data import load_vm
    df = load_vm(vm_id, root)
    return {
        "ts": df["ts"].to_numpy(dtype="datetime64[ns]").astype(np.int64),
        "cpu": df["cpu_pct"].to_numpy(dtype=float),
        "mem": df["mem_pct"].to_numpy(dtype=float),
        "net": df["net"].to_numpy(dtype=float),
        "disk": df["disk"].to_numpy(dtype=float),
        "cores": df["cores"].to_numpy(dtype=float),
        "mem_cap_kb": df["mem_cap_kb"].to_numpy(dtype=float),
    }


def _ns(t: dt.datetime) -> int:
    return int(pd.Timestamp(to_naive_utc(t)).value)


def _none(x: float) -> Optional[float]:
    return None if np.isnan(x) else float(x)


# ============================================================================ adapter

class SimulatedAdapter(CloudAdapter):
    """Offline AWS stand-in with a virtual clock. Seeded and repeatable for a fixed ``start``."""

    def __init__(self, start: dt.date | dt.datetime | None = None, seed: int = 42,
                 region: str = "us-east-1", data_root: str | Path | None = None,
                 fixture: dict | None = None, protected_tag: tuple[str, str] | None = None):
        cfg = get_config()
        self.region = region
        self.seed = seed
        self.data_root = str(data_root) if data_root is not None else None
        self.fixture = copy.deepcopy(fixture if fixture is not None else load_fixture())
        if protected_tag is None:
            protected_tag = (cfg.aws.protected_tag.key, cfg.aws.protected_tag.value)
        self.protected_tag = protected_tag
        self._min_samples = cfg.windows.min_samples_per_day

        if start is None:
            start = dt.datetime.now(dt.timezone.utc).date()
        if isinstance(start, dt.datetime):
            self._now = to_naive_utc(start)
        else:
            self._now = dt.datetime.combine(start, dt.time())
        self.start_day = self._now.date()
        anchor = dt.date.fromisoformat(self.fixture["anchor_day"])
        self.offset = dt.timedelta(days=(self.start_day - anchor).days)
        self._offset_ns = int(self.offset.total_seconds()) * 10**9
        self.data_end = (dt.datetime.combine(dt.date.fromisoformat(self.fixture["trace_last_day"]), dt.time())
                         + dt.timedelta(days=1) + self.offset)

        rng = np.random.default_rng(seed)
        start_dt = dt.datetime.combine(self.start_day, dt.time())
        self.calls: list[tuple[str, str, bool]] = []          # (action, resource_id, dry_run)
        self.denied_actions: set[str] = set()                  # test hook: dry-run -> UnauthorizedOperation
        self.snapshots: dict[str, dict] = {}
        self._stopped: dict[str, list[list[Optional[dt.datetime]]]] = {}
        self._vm: dict[str, int] = {}
        self._instances: dict[str, Instance] = {}
        for spec in self.fixture["instances"]:
            iid = f"i-sim-{spec['vm_id']}"
            tags = {"Name": f"bitbrains-vm-{spec['vm_id']}", "Project": "cloudopt-sim",
                    "Environment": "development", "cloudopt:source-vm": str(spec["vm_id"])}
            if spec.get("protected"):
                tags[protected_tag[0]] = protected_tag[1]
            self._vm[iid] = int(spec["vm_id"])
            self._stopped[iid] = []
            self._instances[iid] = Instance(
                instance_id=iid, instance_type=spec["instance_type"], state="running",
                launch_time=None, region=region, availability_zone=AZS[int(rng.integers(len(AZS)))],
                tags=tags, vcpu=int(spec["cores"]), memory_gb=float(spec["mem_gb"]))
        self._volumes: dict[str, Volume] = {}
        for v in self.fixture["volumes"]:
            self._volumes[v["volume_id"]] = Volume(
                volume_id=v["volume_id"], volume_type=v["volume_type"], size_gb=int(v["size_gb"]),
                state="available", create_time=start_dt - dt.timedelta(days=v["age_days"]),
                region=region, availability_zone=AZS[int(rng.integers(len(AZS)))],
                tags={"Name": v["name"], "Project": "cloudopt-sim"})
        self._addresses: dict[str, Address] = {
            a["allocation_id"]: Address(allocation_id=a["allocation_id"], public_ip=a["public_ip"],
                                        region=region, tags={"Project": "cloudopt-sim"})
            for a in self.fixture["addresses"]}
        self._dbs: dict[str, DbInstance] = {
            d["db_instance_id"]: DbInstance(
                db_instance_id=d["db_instance_id"], db_instance_class=d["db_instance_class"],
                engine=d["engine"], status="available", region=region,
                allocated_storage_gb=d["allocated_storage_gb"],
                create_time=start_dt - dt.timedelta(days=d["age_days"]), tags={"Project": "cloudopt-sim"})
            for d in self.fixture["db_instances"]}
        self._snap_counter = 0
        self._restore_counter = 0

    # ---------------------------------------------------------------- clock
    def now(self) -> dt.datetime:
        """Current simulated time (naive UTC)."""
        return self._now

    def today(self) -> dt.date:
        return self._now.date()

    def advance(self, days: float = 1.0, hours: float = 0.0) -> dt.datetime:
        """Move the virtual clock forward; returns the new ``now()``."""
        delta = dt.timedelta(days=days, hours=hours)
        if delta < dt.timedelta(0):
            raise ValueError("the virtual clock only moves forward")
        self._now += delta
        return self._now

    def to_sim_time(self, trace_time: dt.datetime) -> dt.datetime:
        return trace_time + self.offset

    def to_trace_time(self, sim_time: dt.datetime) -> dt.datetime:
        return sim_time - self.offset

    def source_vm(self, instance_id: str) -> int:
        """Bitbrains VM id replayed by an instance."""
        return self._vm[instance_id]

    # ---------------------------------------------------------------- inventory
    def _trace(self, iid: str) -> dict[str, np.ndarray]:
        return _trace(self._vm[iid], self.data_root)

    def _shape(self, iid: str) -> tuple[int, float] | None:
        """(cores, mem_gb) by ml.data.daily_rows on the latest complete visible valid day."""
        from ml.data import daily_rows
        tr = self._trace(iid)
        sim_ns = tr["ts"] + self._offset_ns
        day_ns = 86400 * 10**9
        today0 = _ns(dt.datetime.combine(self._now.date(), dt.time()))
        for k in range(1, 4):                               # look back a few days for a valid one
            lo, hi = today0 - k * day_ns, today0 - (k - 1) * day_ns
            m = (sim_ns >= lo) & (sim_ns < hi)
            if m.sum() >= self._min_samples:
                df = pd.DataFrame({"ts": pd.to_datetime(tr["ts"][m]), "cpu_pct": tr["cpu"][m],
                                   "mem_pct": tr["mem"][m], "net": tr["net"][m], "disk": tr["disk"][m],
                                   "cores": tr["cores"][m], "mem_cap_kb": tr["mem_cap_kb"][m]})
                row = daily_rows(df).iloc[-1]
                return int(row["cores"]), float(row["mem_gb"])
        return None

    def list_instances(self) -> list[Instance]:
        out = []
        for iid, inst in self._instances.items():
            i = copy.deepcopy(inst)
            tr = self._trace(iid)
            i.launch_time = (pd.Timestamp(int(tr["ts"][0]) + self._offset_ns).to_pydatetime())
            shape = self._shape(iid)
            if shape:
                i.vcpu, i.memory_gb = shape
            out.append(i)
        return out

    def list_volumes(self) -> list[Volume]:
        return [copy.deepcopy(v) for v in self._volumes.values()]

    def list_addresses(self) -> list[Address]:
        return [copy.deepcopy(a) for a in self._addresses.values()]

    def list_db_instances(self) -> list[DbInstance]:
        return [copy.deepcopy(d) for d in self._dbs.values()]

    def instance_type_specs(self, types: Iterable[str]) -> dict[str, InstanceTypeSpec]:
        out = {}
        for t in types:
            s = type_spec(t)
            if s:
                out[t] = InstanceTypeSpec(t, int(s["vcpu"]), float(s["memory_gb"]))
        return out

    # ---------------------------------------------------------------- metrics
    def get_metrics(self, instance_ids: Iterable[str], start: dt.datetime,
                    end: dt.datetime) -> list[MetricRow]:
        lo, hi, now = _ns(start), _ns(end), _ns(self._now)
        rows: list[MetricRow] = []
        for iid in sorted(set(instance_ids)):
            if iid not in self._instances:
                continue
            tr = self._trace(iid)
            sim_ns = tr["ts"] + self._offset_ns
            m = (sim_ns >= lo) & (sim_ns < hi) & (sim_ns <= now)
            for a, b in self._stopped[iid]:
                a_ns = _ns(a)
                b_ns = _ns(b) if b is not None else np.iinfo(np.int64).max
                m &= ~((sim_ns >= a_ns) & (sim_ns < b_ns))
            idx = np.flatnonzero(m)
            stamps = pd.to_datetime(sim_ns[idx]).to_pydatetime()
            cpu, mem, net, disk = tr["cpu"][idx], tr["mem"][idx], tr["net"][idx], tr["disk"][idx]
            for j in range(len(idx)):
                c = _none(cpu[j])
                rows.append(MetricRow(iid, stamps[j], c, c, _none(mem[j]), _none(net[j]), _none(disk[j])))
        return rows

    # ---------------------------------------------------------------- prices
    def hourly_price(self, instance_type: str) -> Optional[float]:
        return bundled_hourly_price(instance_type)

    def volume_gb_month_price(self, volume_type: str) -> Optional[float]:
        return bundled_volume_gb_month_price(volume_type)

    # ---------------------------------------------------------------- actions
    def _result(self, action: str, rid: str, dry_run: bool, error: tuple[str, str] | None,
                **details) -> ActionResult:
        self.calls.append((action, rid, dry_run))
        if error is None and action in self.denied_actions:
            error = ("UnauthorizedOperation", f"You are not authorized to perform: {action}")
        if error:
            return ActionResult(action, rid, dry_run, ok=False, error_code=error[0], message=error[1])
        if dry_run:
            return ActionResult(action, rid, True, ok=True, error_code="DryRunOperation", message=DRY_RUN_MSG)
        return ActionResult(action, rid, False, ok=True, message="ok", details=details)

    def _inst_err(self, iid: str) -> tuple[str, str] | None:
        if iid not in self._instances:
            return ("InvalidInstanceID.NotFound", f"The instance ID '{iid}' does not exist")
        return None

    def stop_instance(self, instance_id: str, dry_run: bool = True) -> ActionResult:
        err = self._inst_err(instance_id)
        prev = None if err else self._instances[instance_id].state
        res = self._result("stop_instance", instance_id, dry_run, err, previous_state=prev)
        if res.ok and not dry_run and prev != "stopped":
            self._instances[instance_id].state = "stopped"
            self._stopped[instance_id].append([self._now, None])
        return res

    def start_instance(self, instance_id: str, dry_run: bool = True) -> ActionResult:
        err = self._inst_err(instance_id)
        prev = None if err else self._instances[instance_id].state
        res = self._result("start_instance", instance_id, dry_run, err, previous_state=prev)
        if res.ok and not dry_run and prev == "stopped":
            self._instances[instance_id].state = "running"
            self._stopped[instance_id][-1][1] = self._now
        return res

    def modify_instance_type(self, instance_id: str, instance_type: str,
                             dry_run: bool = True) -> ActionResult:
        err = self._inst_err(instance_id)
        prev = None
        if not err:
            inst = self._instances[instance_id]
            prev = inst.instance_type
            if type_spec(instance_type) is None:
                err = ("InvalidInstanceAttributeValue", f"unknown instance type '{instance_type}'")
            elif inst.state != "stopped":
                err = ("IncorrectInstanceState",
                       f"The instance '{instance_id}' is not in the 'stopped' state.")
        res = self._result("modify_instance_type", instance_id, dry_run, err,
                           previous_type=prev, new_type=instance_type)
        if res.ok and not dry_run:
            self._instances[instance_id].instance_type = instance_type
        return res

    def create_snapshot(self, volume_id: str, dry_run: bool = True, description: str = "") -> ActionResult:
        err = None if volume_id in self._volumes else (
            "InvalidVolume.NotFound", f"The volume '{volume_id}' does not exist.")
        snap_id = f"snap-sim-{self._snap_counter + 1:04d}"
        vol = self._volumes.get(volume_id)
        res = self._result("create_snapshot", volume_id, dry_run, err, snapshot_id=snap_id, state="completed",
                           volume_size_gb=vol.size_gb if vol else None,
                           volume_type=vol.volume_type if vol else None)
        if res.ok and not dry_run:
            self._snap_counter += 1
            self.snapshots[snap_id] = {"snapshot_id": snap_id, "volume_id": volume_id, "state": "completed",
                                       "size_gb": vol.size_gb, "volume_type": vol.volume_type,
                                       "availability_zone": vol.availability_zone,
                                       "start_time": self._now, "description": description}
        return res

    def delete_volume(self, volume_id: str, dry_run: bool = True) -> ActionResult:
        vol = self._volumes.get(volume_id)
        if vol is None:
            err = ("InvalidVolume.NotFound", f"The volume '{volume_id}' does not exist.")
        elif vol.state != "available":
            err = ("VolumeInUse", f"Volume {volume_id} is currently attached")
        else:
            err = None
        res = self._result("delete_volume", volume_id, dry_run, err)
        if res.ok and not dry_run:
            del self._volumes[volume_id]
        return res

    def release_address(self, allocation_id: str, dry_run: bool = True) -> ActionResult:
        a = self._addresses.get(allocation_id)
        if a is None:
            err = ("InvalidAllocationID.NotFound", f"The allocation ID '{allocation_id}' does not exist")
        elif a.associated:
            err = ("InvalidIPAddress.InUse", f"Address {a.public_ip} is in use")
        else:
            err = None
        res = self._result("release_address", allocation_id, dry_run, err,
                           public_ip=a.public_ip if a else None)
        if res.ok and not dry_run:
            del self._addresses[allocation_id]
        return res

    def create_volume_from_snapshot(self, snapshot_id: str, availability_zone: str,
                                    volume_type: Optional[str] = None,
                                    dry_run: bool = True) -> ActionResult:
        snap = self.snapshots.get(snapshot_id)
        err = None if snap else ("InvalidSnapshot.NotFound", f"The snapshot '{snapshot_id}' does not exist.")
        vol_id = f"vol-sim-r{self._restore_counter + 1:03d}"
        res = self._result("create_volume_from_snapshot", snapshot_id, dry_run, err, volume_id=vol_id,
                           state="available", size_gb=snap["size_gb"] if snap else None,
                           availability_zone=availability_zone)
        if res.ok and not dry_run:
            self._restore_counter += 1
            src = snap["volume_id"]
            self._volumes[vol_id] = Volume(
                volume_id=vol_id, volume_type=volume_type or snap["volume_type"], size_gb=int(snap["size_gb"]),
                state="available", create_time=self._now, region=self.region,
                availability_zone=availability_zone,
                tags={"Name": f"restored-{src}", "Project": "cloudopt-sim", "cloudopt:restored-from": snapshot_id})
        return res

    # ---------------------------------------------------------------- persistence
    def export_state(self) -> dict:
        """JSON-able snapshot of everything that changes after construction (clock, instance
        states/types, stopped intervals, volumes, addresses, snapshots), so a later process
        can continue the same simulated account (``import_state``). The start day fixes the
        trace offset, so it is stored too."""
        iso = lambda t: None if t is None else t.isoformat()  # noqa: E731
        return {
            "start_day": self.start_day.isoformat(),
            "seed": self.seed,
            "now": self._now.isoformat(),
            "instances": {i: {"state": x.state, "instance_type": x.instance_type}
                          for i, x in self._instances.items()},
            "stopped": {i: [[iso(a), iso(b)] for a, b in iv] for i, iv in self._stopped.items()},
            "volumes": [{**dataclasses.asdict(v), "create_time": iso(v.create_time)}
                        for v in self._volumes.values()],
            "addresses": [dataclasses.asdict(a) for a in self._addresses.values()],
            "snapshots": {k: {**v, "start_time": iso(v["start_time"])} for k, v in self.snapshots.items()},
            "snap_counter": self._snap_counter,
            "restore_counter": self._restore_counter,
        }

    def import_state(self, state: dict) -> "SimulatedAdapter":
        """Apply ``export_state`` output (the adapter must have the same ``start_day``)."""
        if dt.date.fromisoformat(state["start_day"]) != self.start_day:
            raise ValueError("state belongs to a simulation with a different start day")
        p = lambda t: None if t is None else dt.datetime.fromisoformat(t)  # noqa: E731
        self._now = p(state["now"])
        for iid, x in state["instances"].items():
            if iid in self._instances:
                self._instances[iid].state = x["state"]
                self._instances[iid].instance_type = x["instance_type"]
        self._stopped = {i: [[p(a), p(b)] for a, b in iv] for i, iv in state["stopped"].items()}
        self._volumes = {v["volume_id"]: Volume(**{**v, "create_time": p(v["create_time"])})
                         for v in state["volumes"]}
        self._addresses = {a["allocation_id"]: Address(**a) for a in state["addresses"]}
        self.snapshots = {k: {**v, "start_time": p(v["start_time"])} for k, v in state["snapshots"].items()}
        self._snap_counter = state["snap_counter"]
        self._restore_counter = state["restore_counter"]
        return self

    @classmethod
    def from_state(cls, state: dict, **kwargs) -> "SimulatedAdapter":
        kwargs.setdefault("seed", state.get("seed", 42))
        return cls(start=dt.date.fromisoformat(state["start_day"]), **kwargs).import_state(state)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Simulated AWS fixture")
    ap.add_argument("--build-fixture", action="store_true", help=f"(re)write {FIXTURE_PATH.name}")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args(argv)
    seed = get_config().split.seed if args.seed is None else args.seed
    fx = compute_fixture(seed)
    if args.build_fixture:
        FIXTURE_PATH.write_text(json.dumps(fx, indent=2) + "\n")
        print(f"wrote {FIXTURE_PATH}")
    for r in fx["instances"]:
        print(f"  VM {r['vm_id']:>3}  {r['class']:<13} cores={r['cores']:<2} mem_gb={r['mem_gb']:<8} "
              f"{r['instance_type']:<11} {'PROTECTED' if r['protected'] else ''}")


if __name__ == "__main__":
    main()
