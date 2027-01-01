"""Real AWS adapter on boto3 (AC-4.4, Guide §9.3, §9.6). **Never run live in the cloud build**
(F13); unit-tested with moto and botocore Stubber in ``tests/test_boto3_adapter.py``.

Credentials come from the normal boto3 chain (``aws configure``, env vars, instance role).
The IAM policy is ``docs/iam_policy.json`` (read-only) plus, only when the executor
should act, ``docs/iam_policy_actions.json`` (see ``docs/README_iam.md``).

Metrics (``get_metrics``), period 300 s, per instance:
    CPUUtilization        Average and Maximum                 -> cpu_avg, cpu_max (%)
    NetworkIn + NetworkOut Sum (bytes per 5 min) / 300 / 1024 -> net_kbps (KB/s)
    EBSReadBytes + EBSWriteBytes Sum, same conversion         -> disk_kbps (KB/s; extra,
                          so the disk features are not all NaN; ``include_disk=False`` drops it)
    CWAgent mem_used_percent Average, dimension InstanceId     -> mem_pct (%; None when the
                          CloudWatch agent is not installed, AC-4.5). The agent config must
                          set ``append_dimensions: {"InstanceId": "${aws:InstanceId}"}``.
Queries are sent in batches of at most 500 per ``GetMetricData`` call (the API limit),
following ``NextToken``.

Prices: Pricing API ``get_products`` (served from us-east-1 whatever the working region),
cached in memory per type; the collector stores the value in ``resources.hourly_price``.
If the Pricing API fails or returns nothing, the bundled table (``catalog``,
``prices_us_east_1.json``) is used instead; ``price_sources`` records which one answered
for every type (``pricing-api`` | ``bundled`` | ``none``) and a log line says so.

AWS-compatible endpoints (LocalStack, moto server; ``config.aws.endpoint_url``,
``docs/LOCALSTACK.md``): ``endpoint_url`` is passed to every client. The emulators do not
implement the Pricing API, so with an endpoint prices come from the bundled table without
calling it. When no credentials are configured, the LocalStack convention ``test`` /
``test`` is used -- only when an endpoint is set; real AWS always uses the normal chain.
``metric_chunk_hours`` splits ``GetMetricData`` time ranges into chunks (valid on AWS too,
just more calls); ``get_adapter`` sets 1 h with an endpoint because moto's
``GetMetricData`` slows down quadratically with the queried range.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any, Callable, Iterable, Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from cloudopt.aws.base import CloudAdapter
from cloudopt.aws.catalog import bundled_hourly_price, bundled_volume_gb_month_price
from cloudopt.aws.types import (ActionResult, Address, DbInstance, Instance, InstanceTypeSpec,
                                MetricRow, Volume, to_naive_utc)

PERIOD = 300                      # seconds, CloudWatch basic monitoring
MAX_QUERIES = 500                 # GetMetricData limit per call
PRICING_REGION = "us-east-1"      # the Pricing API endpoint used for all regions
BYTES_PER_PERIOD_TO_KBPS = 1.0 / PERIOD / 1024.0
EMULATOR_CREDENTIALS = ("test", "test")   # LocalStack / moto convention; never real keys

log = logging.getLogger(__name__)

# Region code -> Pricing API "location" value.
REGION_LOCATIONS = {
    "us-east-1": "US East (N. Virginia)", "us-east-2": "US East (Ohio)",
    "us-west-1": "US West (N. California)", "us-west-2": "US West (Oregon)",
    "ap-south-1": "Asia Pacific (Mumbai)", "ap-southeast-1": "Asia Pacific (Singapore)",
    "ap-southeast-2": "Asia Pacific (Sydney)", "ap-northeast-1": "Asia Pacific (Tokyo)",
    "eu-west-1": "EU (Ireland)", "eu-central-1": "EU (Frankfurt)", "eu-west-2": "EU (London)",
}

# (query key, namespace, metric, stat)
_METRICS = [
    ("cpuavg", "AWS/EC2", "CPUUtilization", "Average"),
    ("cpumax", "AWS/EC2", "CPUUtilization", "Maximum"),
    ("netin", "AWS/EC2", "NetworkIn", "Sum"),
    ("netout", "AWS/EC2", "NetworkOut", "Sum"),
    ("mem", "CWAgent", "mem_used_percent", "Average"),
]
_DISK = [
    ("diskr", "AWS/EC2", "EBSReadBytes", "Sum"),
    ("diskw", "AWS/EC2", "EBSWriteBytes", "Sum"),
]


def _tags(items: list[dict] | None) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in (items or [])}


def _aware(t: dt.datetime) -> dt.datetime:
    return t.replace(tzinfo=dt.timezone.utc) if t.tzinfo is None else t


def ec2_price_filters(instance_type: str, location: str) -> list[dict]:
    """Guide §9.6 filters: on-demand Linux, shared tenancy, no pre-installed software."""
    f = {"instanceType": instance_type, "location": location, "operatingSystem": "Linux",
         "tenancy": "Shared", "preInstalledSw": "NA", "capacitystatus": "Used"}
    return [{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in f.items()]


def ebs_price_filters(volume_type: str, location: str) -> list[dict]:
    f = {"productFamily": "Storage", "volumeApiName": volume_type, "location": location}
    return [{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in f.items()]


def parse_on_demand_usd(price_list_item: str | dict) -> Optional[float]:
    """First positive on-demand USD price in one Pricing API ``PriceList`` entry."""
    item = json.loads(price_list_item) if isinstance(price_list_item, str) else price_list_item
    for term in item.get("terms", {}).get("OnDemand", {}).values():
        for dim in term.get("priceDimensions", {}).values():
            usd = dim.get("pricePerUnit", {}).get("USD")
            if usd is not None and float(usd) > 0:
                return float(usd)
    return None


class Boto3Adapter(CloudAdapter):
    def __init__(self, region: str = "us-east-1", session: boto3.session.Session | None = None,
                 include_disk: bool = True, wait_for_snapshot: bool = True,
                 page_size: int | None = None, endpoint_url: str | None = None,
                 metric_chunk_hours: float | None = None):
        """``page_size`` sets ``describe_instances`` MaxResults (AWS allows 5-1000; default: AWS's).
        ``endpoint_url``: an AWS-compatible endpoint (LocalStack / moto server), None = AWS.
        ``metric_chunk_hours``: split metric reads into time chunks of this length (None = one range)."""
        self.region = region
        self.endpoint_url = endpoint_url or None
        self.session = session or boto3.session.Session(region_name=region)
        if self.endpoint_url and session is None and self.session.get_credentials() is None:
            key, secret = EMULATOR_CREDENTIALS
            self.session = boto3.session.Session(aws_access_key_id=key, aws_secret_access_key=secret,
                                                 region_name=region)
        self.metric_chunk_hours = metric_chunk_hours
        self.price_sources: dict[tuple[str, str], str] = {}
        self.include_disk = include_disk
        self.wait_for_snapshot = wait_for_snapshot
        self.page_size = page_size
        self._clients: dict[str, Any] = {}
        self._price_cache: dict[tuple[str, str], Optional[float]] = {}
        self._spec_cache: dict[str, InstanceTypeSpec] = {}

    # ---------------------------------------------------------------- clients
    def client(self, service: str):
        if service not in self._clients:
            region = PRICING_REGION if service == "pricing" else self.region
            kw = {"endpoint_url": self.endpoint_url} if self.endpoint_url else {}
            self._clients[service] = self.session.client(service, region_name=region, **kw)
        return self._clients[service]

    def _paginate(self, service: str, op: str, key: str, page_size: int | None = None,
                  **kwargs) -> list[dict]:
        pag = self.client(service).get_paginator(op)
        cfg = {"PageSize": page_size} if page_size else {}
        out = []
        for page in pag.paginate(**kwargs, PaginationConfig=cfg):
            out.extend(page.get(key, []))
        return out

    # ---------------------------------------------------------------- inventory
    def list_instances(self) -> list[Instance]:
        reservations = self._paginate("ec2", "describe_instances", "Reservations",
                                      page_size=self.page_size)
        out = []
        for res in reservations:
            for i in res.get("Instances", []):
                state = i.get("State", {}).get("Name", "unknown")
                if state in ("terminated", "shutting-down"):
                    continue
                out.append(Instance(
                    instance_id=i["InstanceId"], instance_type=i["InstanceType"], state=state,
                    launch_time=to_naive_utc(i.get("LaunchTime")), region=self.region,
                    availability_zone=i.get("Placement", {}).get("AvailabilityZone"),
                    tags=_tags(i.get("Tags")), platform=i.get("PlatformDetails", "Linux/UNIX")))
        specs = self.instance_type_specs({i.instance_type for i in out})
        for i in out:
            s = specs.get(i.instance_type)
            if s:
                i.vcpu, i.memory_gb = s.vcpu, s.memory_gb
        return out

    def list_volumes(self) -> list[Volume]:
        out = []
        for v in self._paginate("ec2", "describe_volumes", "Volumes"):
            att = [a for a in v.get("Attachments", []) if a.get("State") in ("attached", "attaching")]
            out.append(Volume(
                volume_id=v["VolumeId"], volume_type=v.get("VolumeType", "gp2"), size_gb=int(v["Size"]),
                state=v["State"], create_time=to_naive_utc(v.get("CreateTime")), region=self.region,
                availability_zone=v.get("AvailabilityZone"),
                attached_instance_id=att[0]["InstanceId"] if att else None, tags=_tags(v.get("Tags"))))
        return out

    def list_addresses(self) -> list[Address]:
        resp = self.client("ec2").describe_addresses()          # not paginated by AWS
        return [Address(allocation_id=a.get("AllocationId", a.get("PublicIp")), public_ip=a["PublicIp"],
                        region=self.region, association_id=a.get("AssociationId"),
                        instance_id=a.get("InstanceId"), domain=a.get("Domain", "vpc"),
                        tags=_tags(a.get("Tags")))
                for a in resp.get("Addresses", [])]

    def list_db_instances(self) -> list[DbInstance]:
        """RDS is inventory only (Guide §9.3 "optionally"): an error (no RDS permission, or an
        emulator started without RDS, e.g. LocalStack ``SERVICES=ec2,cloudwatch``) is logged
        and yields an empty list instead of stopping the whole collection."""
        out = []
        try:
            items = self._paginate("rds", "describe_db_instances", "DBInstances")
        except (ClientError, BotoCoreError) as e:
            log.warning("RDS inventory skipped: %s", e)
            return []
        for d in items:
            out.append(DbInstance(
                db_instance_id=d["DBInstanceIdentifier"], db_instance_class=d["DBInstanceClass"],
                engine=d.get("Engine", ""), status=d.get("DBInstanceStatus", "unknown"), region=self.region,
                allocated_storage_gb=d.get("AllocatedStorage"),
                create_time=to_naive_utc(d.get("InstanceCreateTime")), multi_az=bool(d.get("MultiAZ")),
                tags=_tags(d.get("TagList"))))
        return out

    def instance_type_specs(self, types: Iterable[str]) -> dict[str, InstanceTypeSpec]:
        wanted = sorted(set(types))
        missing = [t for t in wanted if t not in self._spec_cache]
        for k in range(0, len(missing), 100):                   # API accepts up to 100 names
            try:
                items = self._paginate("ec2", "describe_instance_types", "InstanceTypes",
                                       InstanceTypes=missing[k:k + 100])
            except ClientError as e:
                if e.response["Error"]["Code"] != "InvalidInstanceType":
                    raise
                items = []
            for it in items:
                t = it["InstanceType"]
                self._spec_cache[t] = InstanceTypeSpec(
                    t, int(it["VCpuInfo"]["DefaultVCpus"]), it["MemoryInfo"]["SizeInMiB"] / 1024.0)
        return {t: self._spec_cache[t] for t in wanted if t in self._spec_cache}

    # ---------------------------------------------------------------- metrics
    def metric_queries(self, instance_ids: list[str]) -> list[dict]:
        """One ``MetricDataQuery`` per (instance, metric); Id = ``m<idx>_<key>``."""
        defs = _METRICS + (_DISK if self.include_disk else [])
        qs = []
        for n, iid in enumerate(instance_ids):
            for key, ns, name, stat in defs:
                qs.append({"Id": f"m{n}_{key}", "ReturnData": True, "MetricStat": {
                    "Metric": {"Namespace": ns, "MetricName": name,
                               "Dimensions": [{"Name": "InstanceId", "Value": iid}]},
                    "Period": PERIOD, "Stat": stat}})
        return qs

    def _get_metric_data(self, queries: list[dict], start: dt.datetime, end: dt.datetime) -> dict[str, dict]:
        """Query id -> {timestamp: value}, batched at <= 500 queries per call."""
        cw = self.client("cloudwatch")
        values: dict[str, dict] = {}
        for k in range(0, len(queries), MAX_QUERIES):
            batch = queries[k:k + MAX_QUERIES]
            kwargs = {"MetricDataQueries": batch, "StartTime": _aware(start), "EndTime": _aware(end),
                      "ScanBy": "TimestampAscending"}
            while True:
                resp = cw.get_metric_data(**kwargs)
                for r in resp.get("MetricDataResults", []):
                    d = values.setdefault(r["Id"], {})
                    for t, v in zip(r.get("Timestamps", []), r.get("Values", [])):
                        d[to_naive_utc(t)] = float(v)
                token = resp.get("NextToken")
                if not token:
                    break
                kwargs["NextToken"] = token
        return values

    @staticmethod
    def _align(t: dt.datetime, up: bool = False) -> dt.datetime:
        """Round to a PERIOD boundary (AWS advises period-aligned Start/EndTime, and buckets
        then start on the 5-minute marks the samples carry)."""
        t = to_naive_utc(t)
        base = dt.datetime.combine(t.date(), dt.time())
        sec = (t - base).total_seconds()
        k = int(sec // PERIOD)
        if up and sec > k * PERIOD:
            k += 1
        return base + dt.timedelta(seconds=k * PERIOD)

    def get_metrics(self, instance_ids: Iterable[str], start: dt.datetime,
                    end: dt.datetime) -> list[MetricRow]:
        ids = sorted(set(instance_ids))
        if not ids:
            return []
        lo, hi = to_naive_utc(start), to_naive_utc(end)
        a, b = self._align(lo), self._align(hi, up=True)
        if b <= a:
            return []
        queries = self.metric_queries(ids)
        if self.metric_chunk_hours:
            step = dt.timedelta(hours=self.metric_chunk_hours)
            vals: dict[str, dict] = {}
            t = a
            while t < b:
                for qid, d in self._get_metric_data(queries, t, min(t + step, b)).items():
                    vals.setdefault(qid, {}).update(d)
                t += step
        else:
            vals = self._get_metric_data(queries, a, b)
        rows = []
        for n, iid in enumerate(ids):
            q = {key: vals.get(f"m{n}_{key}", {}) for key, *_ in _METRICS + _DISK}
            stamps = sorted(set(q["cpuavg"]) | set(q["cpumax"]) | set(q["netin"]) | set(q["netout"]))
            for t in stamps:
                if not (lo <= t < hi):
                    continue
                net = self._sum_kbps(q["netin"].get(t), q["netout"].get(t))
                disk = self._sum_kbps(q["diskr"].get(t), q["diskw"].get(t)) if self.include_disk else None
                rows.append(MetricRow(iid, t, q["cpuavg"].get(t), q["cpumax"].get(t), q["mem"].get(t),
                                      net, disk))
        return rows

    @staticmethod
    def _sum_kbps(a: Optional[float], b: Optional[float]) -> Optional[float]:
        if a is None and b is None:
            return None
        return ((a or 0.0) + (b or 0.0)) * BYTES_PER_PERIOD_TO_KBPS

    # ---------------------------------------------------------------- prices
    def _price(self, key: tuple[str, str], filters: list[dict]) -> Optional[float]:
        if key not in self._price_cache:
            price, why = None, "Pricing API not emulated at the endpoint"
            if not self.endpoint_url:
                try:
                    resp = self.client("pricing").get_products(ServiceCode="AmazonEC2", Filters=filters,
                                                               FormatVersion="aws_v1", MaxResults=10)
                    for item in resp.get("PriceList", []):
                        price = parse_on_demand_usd(item)
                        if price is not None:
                            break
                    why = "Pricing API returned no price"
                except (ClientError, BotoCoreError) as e:
                    why = f"Pricing API failed: {e}"
            source = "pricing-api"
            if price is None:
                kind, name = key
                price = bundled_hourly_price(name) if kind == "ec2" else bundled_volume_gb_month_price(name)
                source = "bundled" if price is not None else "none"
                log.info("price %s %s: %s -> bundled table (%s)", kind, name, why,
                         price if price is not None else "not listed")
            self.price_sources[key] = source
            self._price_cache[key] = price
        return self._price_cache[key]

    def price_source(self, kind: str, name: str) -> Optional[str]:
        """Where the cached price of ``(kind, name)`` came from: pricing-api | bundled | none."""
        return self.price_sources.get((kind, name))

    @property
    def location(self) -> str:
        return REGION_LOCATIONS.get(self.region, self.region)

    def hourly_price(self, instance_type: str) -> Optional[float]:
        return self._price(("ec2", instance_type), ec2_price_filters(instance_type, self.location))

    def volume_gb_month_price(self, volume_type: str) -> Optional[float]:
        return self._price(("ebs", volume_type), ebs_price_filters(volume_type, self.location))

    # ---------------------------------------------------------------- actions
    def _act(self, action: str, rid: str, dry_run: bool, call: Callable[[], dict],
             details: Callable[[dict], dict] | None = None) -> ActionResult:
        """Run ``call`` (which passes ``DryRun=dry_run``); DryRunOperation -> allowed."""
        try:
            resp = call()
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "ClientError")
            msg = e.response.get("Error", {}).get("Message", str(e))
            if code == "DryRunOperation":
                return ActionResult(action, rid, True, ok=True, error_code=code, message=msg)
            return ActionResult(action, rid, dry_run, ok=False, error_code=code, message=msg)
        return ActionResult(action, rid, dry_run, ok=True, message="ok",
                            details=details(resp) if details else {})

    def stop_instance(self, instance_id: str, dry_run: bool = True) -> ActionResult:
        def det(r):
            s = r["StoppingInstances"][0]
            return {"previous_state": s["PreviousState"]["Name"], "current_state": s["CurrentState"]["Name"]}
        return self._act("stop_instance", instance_id, dry_run,
                         lambda: self.client("ec2").stop_instances(InstanceIds=[instance_id], DryRun=dry_run), det)

    def start_instance(self, instance_id: str, dry_run: bool = True) -> ActionResult:
        def det(r):
            s = r["StartingInstances"][0]
            return {"previous_state": s["PreviousState"]["Name"], "current_state": s["CurrentState"]["Name"]}
        return self._act("start_instance", instance_id, dry_run,
                         lambda: self.client("ec2").start_instances(InstanceIds=[instance_id], DryRun=dry_run), det)

    def modify_instance_type(self, instance_id: str, instance_type: str,
                             dry_run: bool = True) -> ActionResult:
        ec2 = self.client("ec2")
        prev: dict = {}

        def call():
            if not dry_run:
                prev["type"] = ec2.describe_instance_attribute(
                    InstanceId=instance_id, Attribute="instanceType")["InstanceType"]["Value"]
            return ec2.modify_instance_attribute(InstanceId=instance_id, InstanceType={"Value": instance_type},
                                                 DryRun=dry_run)
        return self._act("modify_instance_type", instance_id, dry_run, call,
                         lambda r: {"previous_type": prev.get("type"), "new_type": instance_type})

    def create_snapshot(self, volume_id: str, dry_run: bool = True, description: str = "") -> ActionResult:
        ec2 = self.client("ec2")

        def call():
            r = ec2.create_snapshot(VolumeId=volume_id, Description=description or f"cloudopt {volume_id}",
                                    DryRun=dry_run, TagSpecifications=[{
                                        "ResourceType": "snapshot",
                                        "Tags": [{"Key": "CreatedBy", "Value": "cloudopt"}]}])
            if self.wait_for_snapshot and r.get("State") != "completed":
                ec2.get_waiter("snapshot_completed").wait(SnapshotIds=[r["SnapshotId"]])
                r["State"] = "completed"
            return r
        return self._act("create_snapshot", volume_id, dry_run, call,
                         lambda r: {"snapshot_id": r["SnapshotId"], "state": r.get("State"),
                                    "volume_size_gb": r.get("VolumeSize")})

    def delete_volume(self, volume_id: str, dry_run: bool = True) -> ActionResult:
        return self._act("delete_volume", volume_id, dry_run,
                         lambda: self.client("ec2").delete_volume(VolumeId=volume_id, DryRun=dry_run))

    def release_address(self, allocation_id: str, dry_run: bool = True) -> ActionResult:
        return self._act("release_address", allocation_id, dry_run,
                         lambda: self.client("ec2").release_address(AllocationId=allocation_id, DryRun=dry_run))

    def create_volume_from_snapshot(self, snapshot_id: str, availability_zone: str,
                                    volume_type: Optional[str] = None,
                                    dry_run: bool = True) -> ActionResult:
        kw = {"SnapshotId": snapshot_id, "AvailabilityZone": availability_zone, "DryRun": dry_run,
              "TagSpecifications": [{"ResourceType": "volume", "Tags": [
                  {"Key": "CreatedBy", "Value": "cloudopt"},
                  {"Key": "cloudopt:restored-from", "Value": snapshot_id}]}]}
        if volume_type:
            kw["VolumeType"] = volume_type
        return self._act("create_volume_from_snapshot", snapshot_id, dry_run,
                         lambda: self.client("ec2").create_volume(**kw),
                         lambda r: {"volume_id": r["VolumeId"], "state": r.get("State"),
                                    "size_gb": r.get("Size"), "availability_zone": r.get("AvailabilityZone")})
