"""Seed an AWS-compatible emulator (LocalStack / moto server) with a small, realistic account
(T4.5-LocalStack, AC-4.6). **Refuses to run without an endpoint**: it launches instances and
writes ``AWS/EC2`` metrics, which real AWS neither allows (the ``AWS/`` namespace is reserved)
nor should be billed for.

    python -m cloudopt localstack-seed --endpoint-url http://localhost:4566
    python scripts/localstack_seed.py --endpoint-url http://localhost:4566 [--reset]

What it creates (every resource tagged ``CloudOpt=seed``):

* 6 EC2 instances replaying Bitbrains test-split VMs of the simulated fixture
  (``sim_fixture.json``): 2 Idle (VM 84, 85), 1 Underutilized (VM 1), 2 Active (VM 73, 78)
  and the protected Idle VM 101 (``Environment=production``). These are the fixture VMs whose
  bundled instance type has exactly the trace's vCPU count and (within 0.5 GiB) its memory,
  so ``describe_instance_types`` gives the engine the same ``cores`` / ``mem_gb`` as the trace.
* 1 unattached 100 GB gp3 volume ("old-build-cache"). The emulators stamp ``CreateTime`` with
  the creation time and offer no way to back-date it, so the platform -- correctly -- only
  recommends ``snapshot_delete`` once it is older than 7 days (it is costed as idle waste at once).
* 1 unassociated Elastic IP.
* CloudWatch metrics for the last 14 days at 5-minute resolution, per instance:
  ``AWS/EC2 CPUUtilization`` (``StatisticValues``: Average and Maximum of the samples in the
  5-minute bucket), ``NetworkIn`` / ``NetworkOut`` and ``EBSReadBytes`` / ``EBSWriteBytes`` as
  bytes per 5 minutes (KB/s x 1024 x 300, which ``Boto3Adapter`` turns back into KB/s), and
  ``CWAgent mem_used_percent`` with the ``InstanceId`` dimension.

Time mapping: exactly the simulated adapter's (``SimulatedAdapter.offset``): trace day
2013-09-15 is mapped onto ``aligned_start(today)`` (week-aligned, so weekdays and office hours
are preserved), and samples are pushed up to *now* (wall clock). The replay start day is kept
in the tag ``CloudOpt:replay-start`` and the last pushed timestamp in ``CloudOpt:metrics-until``,
so re-running the seed only adds the samples that became due since (idempotent: no duplicate
datapoints, no duplicate resources). The trace ends 14 days after the replay start; after
that, ``--reset`` and seed again.

Data: ``data/bitbrains`` when downloaded, else the bundled extract
``cloudopt/aws/localstack_replay.csv.gz`` (the six VMs, trace days 2013-09-01 ... 09-29),
so a fresh clone can seed without the 1.3 GB dataset. Rebuild it with ``--build-replay``.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from cloudopt.aws.simulated import SimulatedAdapter, aligned_start, load_fixture

HERE = Path(__file__).resolve().parent
REPLAY_PATH = HERE / "localstack_replay.csv.gz"
SEED_VM_IDS = [84, 85, 1, 73, 78, 101]           # 2 Idle, 1 Underutilized, 2 Active, 1 protected Idle
REPLAY_DAYS = ("2013-09-01", "2013-09-29")       # trace days in the bundled extract (inclusive)
SEED_KEY, SEED_VALUE = "CloudOpt", "seed"
TAG_VM, TAG_START, TAG_UNTIL, TAG_ROLE = ("cloudopt:source-vm", "CloudOpt:replay-start",
                                          "CloudOpt:metrics-until", "CloudOpt:role")
PERIOD = 300
KB_PER_S_TO_BYTES_PER_PERIOD = 1024.0 * PERIOD
BATCH = 500                                      # MetricData per PutMetricData (AWS limit 1000 / 1 MB)
REPLAY_COLUMNS = ["vm_id", "ts", "cpu_pct", "mem_pct", "net_rx", "net_tx", "disk_r", "disk_w"]

log = logging.getLogger(__name__)


# ============================================================================ replay data

def _has_bitbrains(root: str | Path | None = None) -> bool:
    from ml.data import bitbrains_dir
    base = Path(root) if root else bitbrains_dir()
    return (base / "201309" / f"{SEED_VM_IDS[0]}.csv").exists()


def replay_from_bitbrains(vm_ids: list[int] = SEED_VM_IDS, root: str | Path | None = None) -> pd.DataFrame:
    """The replay columns for ``vm_ids`` from the raw trace (trace days ``REPLAY_DAYS``)."""
    from ml.data import load_vm
    lo = pd.Timestamp(REPLAY_DAYS[0])
    hi = pd.Timestamp(REPLAY_DAYS[1]) + pd.Timedelta(days=1)
    frames = []
    for v in vm_ids:
        df = load_vm(v, root)
        df = df[(df["ts"] >= lo) & (df["ts"] < hi)].copy()
        df.insert(0, "vm_id", int(v))
        frames.append(df[REPLAY_COLUMNS])
    return pd.concat(frames, ignore_index=True)


def build_replay(path: str | Path = REPLAY_PATH, root: str | Path | None = None) -> Path:
    """Write the bundled extract (gzip CSV, trace time as Unix seconds)."""
    df = replay_from_bitbrains(SEED_VM_IDS, root)
    out = df.copy()
    out["ts"] = (out["ts"].astype("datetime64[ns]").astype(np.int64) // 10**9).astype(np.int64)
    path = Path(path)
    out.to_csv(path, index=False, float_format="%.10g", compression={"method": "gzip", "mtime": 0})
    return path


def load_replay(vm_ids: list[int] = SEED_VM_IDS, root: str | Path | None = None,
                source: str = "auto") -> tuple[pd.DataFrame, str]:
    """(replay rows, source label). ``source``: auto (dataset if present, else bundled) |
    bitbrains | bundled."""
    if source == "bitbrains" or (source == "auto" and _has_bitbrains(root)):
        return replay_from_bitbrains(vm_ids, root), "data/bitbrains"
    df = pd.read_csv(REPLAY_PATH)
    df = df[df["vm_id"].isin(vm_ids)].copy()
    df["ts"] = pd.to_datetime(df["ts"], unit="s")
    return df, f"bundled {REPLAY_PATH.name}"


def buckets(df: pd.DataFrame, offset: dt.timedelta) -> pd.DataFrame:
    """Trace samples -> one row per (vm, 5-minute bucket of simulated time).

    CPU keeps count / sum / min / max (published as ``StatisticValues``, so CloudWatch's
    Average and Maximum are those of the samples); memory, network and disk are bucket means
    (a rate, converted to bytes per 5 minutes when published)."""
    x = df.copy()
    x["t"] = (pd.to_datetime(x["ts"]) + pd.Timedelta(offset)).dt.floor(f"{PERIOD}s")
    g = x.groupby(["vm_id", "t"], sort=True)
    out = g.agg(cpu_n=("cpu_pct", "count"), cpu_sum=("cpu_pct", "sum"), cpu_min=("cpu_pct", "min"),
                cpu_max=("cpu_pct", "max"), mem=("mem_pct", "mean"), net_rx=("net_rx", "mean"),
                net_tx=("net_tx", "mean"), disk_r=("disk_r", "mean"), disk_w=("disk_w", "mean"))
    return out.reset_index()


def metric_data(iid: str, row: Any) -> list[tuple[str, dict]]:
    """(namespace, MetricDatum) pairs for one bucket of one instance."""
    t = row.t.to_pydatetime().replace(tzinfo=dt.timezone.utc)
    dims = [{"Name": "InstanceId", "Value": iid}]
    out: list[tuple[str, dict]] = []
    if row.cpu_n > 0:
        out.append(("AWS/EC2", {"MetricName": "CPUUtilization", "Dimensions": dims, "Timestamp": t,
                                "Unit": "Percent", "StatisticValues": {
                                    "SampleCount": float(row.cpu_n), "Sum": float(row.cpu_sum),
                                    "Minimum": float(row.cpu_min), "Maximum": float(row.cpu_max)}}))
    for name, col in (("NetworkIn", "net_rx"), ("NetworkOut", "net_tx"),
                      ("EBSReadBytes", "disk_r"), ("EBSWriteBytes", "disk_w")):
        v = getattr(row, col)
        if not pd.isna(v):
            out.append(("AWS/EC2", {"MetricName": name, "Dimensions": dims, "Timestamp": t, "Unit": "Bytes",
                                    "Value": float(v) * KB_PER_S_TO_BYTES_PER_PERIOD}))
    if not pd.isna(row.mem):
        out.append(("CWAgent", {"MetricName": "mem_used_percent", "Dimensions": dims, "Timestamp": t,
                                "Unit": "Percent", "Value": float(row.mem)}))
    return out


# ============================================================================ emulator account

def _tags(items) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in (items or [])}


def _tag_list(d: dict[str, str]) -> list[dict[str, str]]:
    return [{"Key": k, "Value": v} for k, v in d.items()]


def _utc(t: dt.datetime) -> dt.datetime:
    return t.replace(tzinfo=dt.timezone.utc) if t.tzinfo is None else t.astimezone(dt.timezone.utc)


class Seeder:
    """Talks to the emulator through the same ``Boto3Adapter`` clients the platform uses
    (endpoint, region and the ``test``/``test`` credential fallback)."""

    def __init__(self, endpoint_url: str, region: str = "us-east-1", protected_tag: tuple[str, str] | None = None,
                 batch_size: int = BATCH):
        if not endpoint_url:
            raise ValueError("localstack-seed needs an endpoint URL (LocalStack / moto server); "
                             "it never runs against real AWS")
        from cloudopt.aws.boto3_adapter import Boto3Adapter
        from cloudopt.config import get_config
        if protected_tag is None:
            t = get_config().aws.protected_tag
            protected_tag = (t.key, t.value)
        self.protected_tag = protected_tag
        self.region = region
        self.adapter = Boto3Adapter(region=region, endpoint_url=endpoint_url)
        self.ec2 = self.adapter.client("ec2")
        self.cw = self.adapter.client("cloudwatch")
        self.batch_size = batch_size
        self.fixture = load_fixture()
        self.spec = {int(r["vm_id"]): r for r in self.fixture["instances"]}

    # ---------------------------------------------------------------- lookups
    def seeded_instances(self) -> dict[int, dict]:
        """vm_id -> describe_instances entry (not terminated) for seeded instances."""
        out: dict[int, dict] = {}
        pag = self.ec2.get_paginator("describe_instances")
        for page in pag.paginate(Filters=[{"Name": f"tag:{SEED_KEY}", "Values": [SEED_VALUE]}]):
            for res in page.get("Reservations", []):
                for i in res.get("Instances", []):
                    if i.get("State", {}).get("Name") in ("terminated", "shutting-down"):
                        continue
                    tags = _tags(i.get("Tags"))
                    if tags.get(SEED_KEY) == SEED_VALUE and TAG_VM in tags:
                        out[int(tags[TAG_VM])] = i
        return out

    def seeded_volumes(self) -> list[dict]:
        return [v for v in self.ec2.describe_volumes().get("Volumes", [])
                if _tags(v.get("Tags")).get(SEED_KEY) == SEED_VALUE]

    def seeded_addresses(self) -> list[dict]:
        return [a for a in self.ec2.describe_addresses().get("Addresses", [])
                if _tags(a.get("Tags")).get(SEED_KEY) == SEED_VALUE]

    def _ami(self) -> str:
        for kw in ({"Owners": ["amazon"]}, {}):
            imgs = self.ec2.describe_images(**kw).get("Images", [])
            if imgs:
                return sorted(imgs, key=lambda i: i["ImageId"])[0]["ImageId"]
        raise RuntimeError("the emulator lists no AMIs to launch instances from")

    # ---------------------------------------------------------------- resources
    def ensure_instances(self, start_day: dt.date) -> tuple[dict[int, str], list[int]]:
        """Create the missing seeded instances. Returns ({vm_id: instance_id}, created vm ids)."""
        have = self.seeded_instances()
        created = []
        ami = None
        for vm in SEED_VM_IDS:
            if vm in have:
                continue
            s = self.spec[vm]
            ami = ami or self._ami()
            env = self.protected_tag if s.get("protected") else ("Environment", "development")
            tags = {"Name": f"bitbrains-vm-{vm}", SEED_KEY: SEED_VALUE, "Project": "cloudopt-localstack",
                    TAG_VM: str(vm), TAG_START: start_day.isoformat(), env[0]: env[1]}
            r = self.ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, InstanceType=s["instance_type"],
                                       TagSpecifications=[{"ResourceType": "instance", "Tags": _tag_list(tags)}])
            have[vm] = r["Instances"][0]
            created.append(vm)
        return {vm: have[vm]["InstanceId"] for vm in SEED_VM_IDS}, created

    def ensure_volume(self) -> tuple[str, bool]:
        vols = [v for v in self.seeded_volumes() if _tags(v.get("Tags")).get(TAG_ROLE) == "unattached-volume"]
        if vols:
            return vols[0]["VolumeId"], False
        tags = {"Name": "old-build-cache", SEED_KEY: SEED_VALUE, TAG_ROLE: "unattached-volume",
                "Project": "cloudopt-localstack"}
        v = self.ec2.create_volume(AvailabilityZone=f"{self.region}a", Size=100, VolumeType="gp3",
                                   TagSpecifications=[{"ResourceType": "volume", "Tags": _tag_list(tags)}])
        return v["VolumeId"], True

    def ensure_address(self) -> tuple[str, bool]:
        addrs = self.seeded_addresses()
        if addrs:
            return addrs[0]["AllocationId"], False
        a = self.ec2.allocate_address(Domain="vpc")
        self.ec2.create_tags(Resources=[a["AllocationId"]], Tags=_tag_list(
            {"Name": "unused-eip", SEED_KEY: SEED_VALUE, TAG_ROLE: "unused-eip", "Project": "cloudopt-localstack"}))
        return a["AllocationId"], True

    # ---------------------------------------------------------------- metrics
    def put(self, namespace: str, data: list[dict]) -> int:
        calls = 0
        for k in range(0, len(data), self.batch_size):
            self.cw.put_metric_data(Namespace=namespace, MetricData=data[k:k + self.batch_size])
            calls += 1
        return calls

    def push_metrics(self, ids: dict[int, str], start_day: dt.date, now: dt.datetime,
                     history_days: int = 14, data_root: str | Path | None = None,
                     source: str = "auto") -> dict[str, Any]:
        """Push every bucket in ``(metrics-until, now]`` (first time: ``[now - 14 days, now]``)."""
        now = _utc(now).replace(tzinfo=None)
        offset = SimulatedAdapter(start=start_day).offset            # the simulated adapter's mapping
        inst = self.seeded_instances()
        lo_default = now - dt.timedelta(days=history_days)
        lows = {}
        for vm, iid in ids.items():
            until = _tags(inst[vm].get("Tags")).get(TAG_UNTIL)
            lows[vm] = (dt.datetime.fromisoformat(until) + dt.timedelta(seconds=1)) if until else lo_default
        if all(lows[vm] > now for vm in ids):
            return {"datapoints": 0, "put_calls": 0, "source": None, "per_instance": {}}

        replay, src = load_replay(list(ids), data_root, source)
        b = buckets(replay, offset)
        per: dict[str, int] = {}
        by_ns: dict[str, list[dict]] = {"AWS/EC2": [], "CWAgent": []}
        last: dict[int, dt.datetime] = {}
        for vm, iid in ids.items():
            rows = b[(b["vm_id"] == vm) & (b["t"] >= pd.Timestamp(lows[vm])) & (b["t"] <= pd.Timestamp(now))]
            n = 0
            for row in rows.itertuples(index=False):
                for ns, d in metric_data(iid, row):
                    by_ns[ns].append(d)
                    n += 1
            per[iid] = n
            if len(rows):
                last[vm] = rows["t"].max().to_pydatetime()
        calls = sum(self.put(ns, data) for ns, data in by_ns.items() if data)
        for vm, t in last.items():                                    # mark only after a successful put
            self.ec2.create_tags(Resources=[ids[vm]], Tags=[{"Key": TAG_UNTIL, "Value": t.isoformat()}])
        return {"datapoints": int(sum(per.values())), "put_calls": calls, "source": src, "per_instance": per}

    # ---------------------------------------------------------------- top level
    def seed(self, now: dt.datetime | None = None, data_root: str | Path | None = None,
             source: str = "auto") -> dict[str, Any]:
        now = _utc(now or dt.datetime.now(dt.timezone.utc)).replace(tzinfo=None)
        existing = self.seeded_instances()
        starts = {_tags(i.get("Tags")).get(TAG_START) for i in existing.values()} - {None}
        start_day = (dt.date.fromisoformat(sorted(starts)[0]) if starts
                     else aligned_start(now.date(), self.fixture))
        ids, created = self.ensure_instances(start_day)
        vol, vol_new = self.ensure_volume()
        eip, eip_new = self.ensure_address()
        m = self.push_metrics(ids, start_day, now, data_root=data_root, source=source)
        trace_end = (dt.datetime.combine(dt.date.fromisoformat(self.fixture["trace_last_day"]), dt.time())
                     + dt.timedelta(days=1) + SimulatedAdapter(start=start_day).offset)
        return {
            "endpoint_url": self.adapter.endpoint_url, "region": self.region, "now": now.isoformat(),
            "replay_start_day": start_day.isoformat(), "replay_data_until": trace_end.isoformat(),
            "instances": {str(vm): {"instance_id": ids[vm], "class": self.spec[vm]["class"],
                                    "instance_type": self.spec[vm]["instance_type"],
                                    "protected": bool(self.spec[vm].get("protected")),
                                    "created": vm in created} for vm in SEED_VM_IDS},
            "volume": {"volume_id": vol, "created": vol_new},
            "address": {"allocation_id": eip, "created": eip_new},
            "metrics": m,
        }

    def reset(self) -> dict[str, Any]:
        """Terminate / delete / release everything tagged ``CloudOpt=seed`` (metrics stay in the
        emulator under the old instance ids; new instances get new ids)."""
        inst = [i["InstanceId"] for i in self.seeded_instances().values()]
        if inst:
            self.ec2.terminate_instances(InstanceIds=inst)
        vols = [v["VolumeId"] for v in self.seeded_volumes()]
        for v in vols:
            self.ec2.delete_volume(VolumeId=v)
        addrs = [a["AllocationId"] for a in self.seeded_addresses()]
        for a in addrs:
            self.ec2.release_address(AllocationId=a)
        return {"terminated": inst, "deleted_volumes": vols, "released": addrs}


# ============================================================================ CLI

def build_parser(prog: str = "python -m cloudopt localstack-seed") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=prog, description="Seed LocalStack / moto server with a CloudOpt demo account")
    add_arguments(ap)
    return ap


def add_arguments(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--endpoint-url", help="emulator URL (default: config aws.endpoint_url, "
                                           "CLOUDOPT_AWS__ENDPOINT_URL)")
    ap.add_argument("--region", help="default: config aws.region")
    ap.add_argument("--reset", action="store_true", help="remove the seeded resources first")
    ap.add_argument("--source", choices=["auto", "bitbrains", "bundled"], default="auto",
                    help="replay data: data/bitbrains if present (auto), or the bundled extract")
    ap.add_argument("--build-replay", action="store_true",
                    help=f"rewrite {REPLAY_PATH.name} from data/bitbrains and exit")


def run(args: argparse.Namespace) -> dict[str, Any]:
    from cloudopt.config import get_config
    if args.build_replay:
        p = build_replay()
        return {"wrote": str(p), "bytes": p.stat().st_size}
    cfg = get_config()
    endpoint = args.endpoint_url or cfg.aws.endpoint_url
    s = Seeder(endpoint, region=args.region or cfg.aws.region,
               protected_tag=(cfg.aws.protected_tag.key, cfg.aws.protected_tag.value))
    out: dict[str, Any] = {}
    if args.reset:
        out["reset"] = s.reset()
    out.update(s.seed(source=args.source))
    return out


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    print(json.dumps(run(args), indent=2, default=str))


if __name__ == "__main__":
    main()
