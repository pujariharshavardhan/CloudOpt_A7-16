"""T4.3: Boto3 adapter against moto (EC2, CloudWatch, RDS) and botocore Stubber (Pricing API).

No real AWS call is possible: fake credentials, ``moto.mock_aws`` around every boto3 use,
and the Pricing client is stubbed (moto does not implement it).
"""
import datetime as dt
import json

import boto3
import pytest
from botocore.stub import Stubber

moto = pytest.importorskip("moto")
from moto import mock_aws  # noqa: E402

from cloudopt.aws.boto3_adapter import (MAX_QUERIES, Boto3Adapter, ebs_price_filters,  # noqa: E402
                                        ec2_price_filters, parse_on_demand_usd)

REGION = "us-east-1"
T0 = dt.datetime(2026, 11, 18, 0, 0)            # naive UTC, like the rest of the platform


@pytest.fixture(autouse=True)
def fake_aws_env(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_SECURITY_TOKEN": "testing", "AWS_SESSION_TOKEN": "testing",
                 "AWS_DEFAULT_REGION": REGION}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_PROFILE", raising=False)


@pytest.fixture
def aws():
    with mock_aws():
        yield boto3.session.Session(region_name=REGION)


@pytest.fixture
def adapter(aws):
    return Boto3Adapter(region=REGION, session=aws)


def run(aws, n=1, itype="t3.large", tags=None):
    ec2 = aws.client("ec2")
    ami = ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]
    kw = {"TagSpecifications": [{"ResourceType": "instance",
                                 "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}]} if tags else {}
    ids = []
    for _ in range(n):                                    # one reservation each -> real pagination
        r = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, InstanceType=itype, **kw)
        ids.append(r["Instances"][0]["InstanceId"])
    return ids


def put(aws, iid, name, value, t, ns="AWS/EC2"):
    aws.client("cloudwatch").put_metric_data(Namespace=ns, MetricData=[{
        "MetricName": name, "Dimensions": [{"Name": "InstanceId", "Value": iid}],
        "Timestamp": t.replace(tzinfo=dt.timezone.utc), "Value": value}])


# ---------------------------------------------------------------- inventory

def test_describe_instances_collects_all_pages(aws):
    ids = run(aws, 11) + run(aws, 1, "m5.xlarge", {"Environment": "production", "Name": "db"})
    a = Boto3Adapter(region=REGION, session=aws, page_size=5)
    pages = list(aws.client("ec2").get_paginator("describe_instances")
                 .paginate(PaginationConfig={"PageSize": 5}))
    assert len(pages) >= 3                                  # the paginator really pages
    inst = a.list_instances()
    assert sorted(i.instance_id for i in inst) == sorted(ids)
    big = next(i for i in inst if i.instance_type == "m5.xlarge")
    assert big.tags == {"Environment": "production", "Name": "db"}
    assert (big.vcpu, big.memory_gb) == (4, 16.0)            # from describe_instance_types
    assert all(i.launch_time.tzinfo is None for i in inst)


def test_terminated_instances_skipped(aws, adapter):
    keep, gone = run(aws, 2)
    aws.client("ec2").terminate_instances(InstanceIds=[gone])
    assert [i.instance_id for i in adapter.list_instances()] == [keep]


def test_instance_type_specs(adapter):
    specs = adapter.instance_type_specs(["t3.large", "r5.2xlarge"])
    assert specs["t3.large"].vcpu == 2 and specs["t3.large"].memory_gb == 8.0
    assert specs["r5.2xlarge"].memory_gb == 64.0 and specs["r5.2xlarge"].family == "r5"
    assert adapter.instance_type_specs(["bogus.type"]) == {}


def test_available_volumes_are_unattached(aws, adapter):
    ec2 = aws.client("ec2")
    iid = run(aws)[0]
    free = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp3")["VolumeId"]
    used = ec2.create_volume(AvailabilityZone="us-east-1a", Size=8, VolumeType="gp2")["VolumeId"]
    ec2.attach_volume(VolumeId=used, InstanceId=iid, Device="/dev/sdf")
    vols = {v.volume_id: v for v in adapter.list_volumes()}
    assert vols[free].unattached and vols[free].size_gb == 100 and vols[free].volume_type == "gp3"
    assert not vols[used].unattached and vols[used].attached_instance_id == iid


def test_unassociated_addresses_flagged(aws, adapter):
    ec2 = aws.client("ec2")
    iid = run(aws)[0]
    free = ec2.allocate_address(Domain="vpc")["AllocationId"]
    used = ec2.allocate_address(Domain="vpc")["AllocationId"]
    ec2.associate_address(AllocationId=used, InstanceId=iid)
    a = {x.allocation_id: x for x in adapter.list_addresses()}
    assert not a[free].associated and a[used].associated and a[used].instance_id == iid


def test_db_instances(aws, adapter):
    aws.client("rds").create_db_instance(DBInstanceIdentifier="orders", DBInstanceClass="db.t3.medium",
                                         Engine="mysql", MasterUsername="admin",
                                         MasterUserPassword="not-a-secret-1", AllocatedStorage=20)
    [d] = adapter.list_db_instances()
    assert (d.db_instance_id, d.db_instance_class, d.engine, d.allocated_storage_gb) == \
        ("orders", "db.t3.medium", "mysql", 20)


# ---------------------------------------------------------------- metrics

def test_metrics_units_and_missing_memory(aws, adapter):
    with_agent, no_agent = run(aws, 2)
    for iid in (with_agent, no_agent):
        put(aws, iid, "CPUUtilization", 12.5, T0)
        put(aws, iid, "NetworkIn", 307200.0, T0)          # bytes in 5 min
        put(aws, iid, "NetworkOut", 0.0, T0)
        put(aws, iid, "EBSReadBytes", 153600.0, T0)
    put(aws, with_agent, "mem_used_percent", 41.0, T0, ns="CWAgent")

    rows = adapter.get_metrics([no_agent, with_agent], T0 - dt.timedelta(hours=1), T0 + dt.timedelta(hours=1))
    by = {r.resource_id: r for r in rows}
    assert len(rows) == 2
    r = by[with_agent]
    assert r.timestamp == T0 and r.timestamp.tzinfo is None
    assert r.cpu_avg == 12.5 and r.cpu_max == 12.5
    assert r.net_kbps == pytest.approx(1.0)               # 307200 B / 300 s / 1024 = 1 KB/s
    assert r.disk_kbps == pytest.approx(0.5)
    assert r.mem_pct == 41.0
    assert by[no_agent].mem_pct is None                    # AC-4.5: no CloudWatch agent -> NULL


def test_network_in_conversion_exact(aws, adapter):
    iid = run(aws)[0]
    put(aws, iid, "CPUUtilization", 1.0, T0)
    put(aws, iid, "NetworkIn", 3_072_000.0, T0)           # -> 10 KB/s
    [r] = adapter.get_metrics([iid], T0, T0 + dt.timedelta(minutes=5))
    assert r.net_kbps == pytest.approx(10.0)


def test_get_metric_data_batched_at_500(aws, adapter):
    ids = [f"i-{n:017x}" for n in range(150)]             # metrics need no real instance
    qs = adapter.metric_queries(ids)
    assert len(qs) == 150 * 7 and len({q["Id"] for q in qs}) == len(qs)
    assert all(q["MetricStat"]["Period"] == 300 for q in qs)
    names = {(q["MetricStat"]["Metric"]["Namespace"], q["MetricStat"]["Metric"]["MetricName"],
              q["MetricStat"]["Stat"]) for q in qs}
    assert {("AWS/EC2", "CPUUtilization", "Average"), ("AWS/EC2", "CPUUtilization", "Maximum"),
            ("AWS/EC2", "NetworkIn", "Sum"), ("AWS/EC2", "NetworkOut", "Sum"),
            ("CWAgent", "mem_used_percent", "Average")} <= names

    cw = adapter.client("cloudwatch")
    sizes, real = [], cw.get_metric_data

    def spy(**kw):
        sizes.append(len(kw["MetricDataQueries"]))
        return real(**kw)
    cw.get_metric_data = spy
    put(aws, ids[149], "CPUUtilization", 7.0, T0)
    rows = adapter.get_metrics(ids, T0, T0 + dt.timedelta(minutes=5))
    assert sizes == [500, 500, 50] and max(sizes) <= MAX_QUERIES
    assert [(r.resource_id, r.cpu_avg) for r in rows] == [(ids[149], 7.0)]


def test_no_disk_option(aws):
    a = Boto3Adapter(region=REGION, session=aws, include_disk=False)
    assert len(a.metric_queries(["i-1"])) == 5


# ---------------------------------------------------------------- pricing (Stubber)

def _price_item(usd: str) -> str:
    return json.dumps({"product": {"attributes": {}}, "terms": {"OnDemand": {"X.Y": {"priceDimensions": {
        "X.Y.Z": {"unit": "Hrs", "pricePerUnit": {"USD": usd}}}}}}})


def test_hourly_price_uses_guide_filters_and_caches(adapter):
    pricing = adapter.client("pricing")
    assert pricing.meta.region_name == "us-east-1"
    expected = {"ServiceCode": "AmazonEC2", "Filters": ec2_price_filters("t3.large", "US East (N. Virginia)"),
                "FormatVersion": "aws_v1", "MaxResults": 10}
    fields = {f["Field"]: f["Value"] for f in expected["Filters"]}
    assert fields == {"instanceType": "t3.large", "location": "US East (N. Virginia)", "operatingSystem": "Linux",
                      "tenancy": "Shared", "preInstalledSw": "NA", "capacitystatus": "Used"}
    with Stubber(pricing) as st:
        st.add_response("get_products", {"PriceList": [_price_item("0.0832000000")], "FormatVersion": "aws_v1"},
                        expected)
        assert adapter.hourly_price("t3.large") == 0.0832
        assert adapter.hourly_price("t3.large") == 0.0832     # cached: no second call
        st.assert_no_pending_responses()


def test_volume_price_and_unknown(adapter):
    pricing = adapter.client("pricing")
    with Stubber(pricing) as st:
        st.add_response("get_products", {"PriceList": [_price_item("0.0800000000")]},
                        {"ServiceCode": "AmazonEC2", "Filters": ebs_price_filters("gp3", "US East (N. Virginia)"),
                         "FormatVersion": "aws_v1", "MaxResults": 10})
        st.add_response("get_products", {"PriceList": []})
        assert adapter.volume_gb_month_price("gp3") == 0.08
        assert adapter.hourly_price("x9.unknown") is None


def test_parse_on_demand_skips_zero_prices():
    item = {"terms": {"OnDemand": {"a": {"priceDimensions": {
        "1": {"pricePerUnit": {"USD": "0.0000000000"}}, "2": {"pricePerUnit": {"USD": "0.096"}}}}}}}
    assert parse_on_demand_usd(item) == 0.096
    assert parse_on_demand_usd({"terms": {}}) is None


# ---------------------------------------------------------------- actions

def state(aws, iid):
    return aws.client("ec2").describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]["State"]["Name"]


def test_dry_run_operation_means_allowed_and_changes_nothing(aws, adapter):
    iid = run(aws)[0]
    r = adapter.stop_instance(iid, dry_run=True)
    assert r.ok and r.dry_run and r.error_code == "DryRunOperation"
    assert state(aws, iid) == "running"


def test_stop_modify_start(aws, adapter):
    iid = run(aws)[0]
    r = adapter.stop_instance(iid, dry_run=False)
    assert r.ok and r.details["previous_state"] == "running"
    assert state(aws, iid) == "stopped"
    assert adapter.modify_instance_type(iid, "t3.medium", dry_run=True).ok
    r = adapter.modify_instance_type(iid, "t3.medium", dry_run=False)
    assert r.ok and r.details == {"previous_type": "t3.large", "new_type": "t3.medium"}
    assert adapter.list_instances()[0].instance_type == "t3.medium"
    assert adapter.start_instance(iid, dry_run=False).ok and state(aws, iid) == "running"


def test_snapshot_and_delete_volume(aws, adapter):
    vid = aws.client("ec2").create_volume(AvailabilityZone="us-east-1a", Size=20, VolumeType="gp3")["VolumeId"]
    assert adapter.create_snapshot(vid, dry_run=True).ok
    assert aws.client("ec2").describe_snapshots(
        Filters=[{"Name": "volume-id", "Values": [vid]}])["Snapshots"] == []
    r = adapter.create_snapshot(vid, dry_run=False)
    assert r.ok and r.details["snapshot_id"].startswith("snap-") and r.details["state"] == "completed"
    assert adapter.delete_volume(vid, dry_run=True).ok and len(adapter.list_volumes()) == 1
    assert adapter.delete_volume(vid, dry_run=False).ok and adapter.list_volumes() == []


def test_create_volume_from_snapshot(aws, adapter):
    vid = aws.client("ec2").create_volume(AvailabilityZone="us-east-1a", Size=20, VolumeType="gp3")["VolumeId"]
    snap = adapter.create_snapshot(vid, dry_run=False).details["snapshot_id"]
    assert adapter.delete_volume(vid, dry_run=False).ok and adapter.list_volumes() == []
    r = adapter.create_volume_from_snapshot(snap, "us-east-1a", "gp3", dry_run=True)
    assert r.ok and r.error_code == "DryRunOperation" and adapter.list_volumes() == []
    r = adapter.create_volume_from_snapshot(snap, "us-east-1a", "gp3", dry_run=False)
    assert r.ok and r.details["volume_id"].startswith("vol-")
    vols = adapter.list_volumes()
    assert [v.volume_id for v in vols] == [r.details["volume_id"]] and vols[0].size_gb == 20
    assert vols[0].tags.get("cloudopt:restored-from") == snap


def test_release_address(aws, adapter):
    alloc = aws.client("ec2").allocate_address(Domain="vpc")["AllocationId"]
    assert adapter.release_address(alloc, dry_run=True).ok and len(adapter.list_addresses()) == 1
    assert adapter.release_address(alloc, dry_run=False).ok and adapter.list_addresses() == []


def test_client_errors_reported_not_raised(aws, adapter):
    r = adapter.stop_instance("i-0123456789abcdef0", dry_run=False)
    assert not r.ok and r.error_code == "InvalidInstanceID.NotFound"


def test_unauthorized_dry_run_is_a_failure(adapter):
    ec2 = adapter.client("ec2")
    with Stubber(ec2) as st:
        st.add_client_error("stop_instances", service_error_code="UnauthorizedOperation",
                            service_message="You are not authorized to perform this operation.",
                            http_status_code=403)
        r = adapter.stop_instance("i-1", dry_run=True)
    assert not r.ok and r.error_code == "UnauthorizedOperation"


# ---------------------------------------------------------------- endpoint support (AC-4.6)

def test_endpoint_url_reaches_every_client(monkeypatch, tmp_path):
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SECURITY_TOKEN", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    a = Boto3Adapter(region=REGION, endpoint_url="http://localhost:4566")
    for svc in ("ec2", "cloudwatch", "rds", "pricing"):
        assert a.client(svc).meta.endpoint_url == "http://localhost:4566"
    creds = a.session.get_credentials()
    assert (creds.access_key, creds.secret_key) == ("test", "test")      # emulator convention


def test_no_dummy_credentials_without_endpoint(monkeypatch, tmp_path):
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SECURITY_TOKEN", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    a = Boto3Adapter(region=REGION)
    assert a.endpoint_url is None and a.session.get_credentials() is None   # real AWS: normal chain only
    assert "amazonaws.com" in a.client("ec2").meta.endpoint_url


def test_existing_credentials_kept_with_endpoint():
    a = Boto3Adapter(region=REGION, endpoint_url="http://localhost:4566")
    assert a.session.get_credentials().access_key == "testing"           # from the fake env, not test/test


def test_endpoint_prices_come_from_bundled_table():
    a = Boto3Adapter(region=REGION, endpoint_url="http://localhost:4566")
    with Stubber(a.client("pricing")) as st:                               # no response queued: any call fails
        assert a.hourly_price("t3.large") == 0.0832
        assert a.volume_gb_month_price("gp3") == 0.08
        st.assert_no_pending_responses()
    assert a.price_source("ec2", "t3.large") == "bundled" and a.price_source("ebs", "gp3") == "bundled"


def test_pricing_failure_or_empty_falls_back_to_bundled(adapter):
    with Stubber(adapter.client("pricing")) as st:
        st.add_client_error("get_products", service_error_code="AccessDeniedException", http_status_code=400)
        st.add_response("get_products", {"PriceList": []})
        st.add_response("get_products", {"PriceList": [_price_item("0.1000000000")]})
        assert adapter.hourly_price("t3.large") == 0.0832                  # failed -> bundled
        assert adapter.hourly_price("m5.large") == 0.096                    # empty -> bundled
        assert adapter.hourly_price("r5.large") == 0.1                      # Pricing API answer wins
    assert adapter.price_sources == {("ec2", "t3.large"): "bundled", ("ec2", "m5.large"): "bundled",
                                     ("ec2", "r5.large"): "pricing-api"}


def test_rds_errors_do_not_stop_inventory(adapter):
    with Stubber(adapter.client("rds")) as st:
        st.add_client_error("describe_db_instances", service_error_code="InternalFailure",
                            service_message="Service 'rds' is not enabled", http_status_code=501)
        assert adapter.list_db_instances() == []


def test_metric_reads_are_period_aligned_and_chunked(aws):
    a = Boto3Adapter(region=REGION, session=aws, metric_chunk_hours=1.0)
    iid = run(aws)[0]
    for k in range(36):                                                   # 3 hours of 5-minute points
        put(aws, iid, "CPUUtilization", float(k), T0 + dt.timedelta(minutes=5 * k))
    cw = a.client("cloudwatch")
    calls, real = [], cw.get_metric_data

    def spy(**kw):
        calls.append((kw["StartTime"], kw["EndTime"]))
        return real(**kw)
    cw.get_metric_data = spy
    rows = a.get_metrics([iid], T0 + dt.timedelta(minutes=2), T0 + dt.timedelta(hours=2, minutes=33))
    utc = dt.timezone.utc
    assert calls[0][0] == T0.replace(tzinfo=utc)                          # start rounded down to 5 min
    assert calls[-1][1] == (T0 + dt.timedelta(hours=2, minutes=35)).replace(tzinfo=utc)   # end rounded up
    assert len(calls) == 3                                                # 1-hour chunks
    assert [r.cpu_avg for r in rows] == [float(k) for k in range(1, 31)]  # [start, end) kept exactly
