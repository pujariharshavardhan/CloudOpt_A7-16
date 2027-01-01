"""T4.2: CloudAdapter interface and the simulated adapter (AC-4.2, AC-4.3)."""
import collections
import dataclasses
import datetime as dt
import inspect
import json

import numpy as np
import pandas as pd
import pytest

from cloudopt.aws import CloudAdapter, get_adapter
from cloudopt.aws.catalog import (bundled_hourly_price, bundled_volume_gb_month_price, eip_idle_hourly,
                                  load_prices, load_type_ladder, next_smaller, type_for_vm)
from cloudopt.aws.simulated import (SimulatedAdapter, aligned_start, build_fixture, default_test_vms, load_fixture,
                                    _prepared_daily)
from cloudopt.config import get_config, load_config
from ml.data import bitbrains_dir, load_vm

START = dt.date(2026, 11, 19)
DAY = dt.timedelta(days=1)

pytestmark = pytest.mark.skipif(not (bitbrains_dir() / "201309" / "1.csv").exists(),
                                reason="Bitbrains data not downloaded")


@pytest.fixture
def sim():
    return SimulatedAdapter(start=START)


@pytest.fixture(scope="module")
def inventory():
    return SimulatedAdapter(start=START).list_instances()


# ---------------------------------------------------------------- interface

def test_interface_has_exactly_the_ac42_methods():
    expected = {"list_instances", "list_volumes", "list_addresses", "list_db_instances",
                "instance_type_specs", "get_metrics", "hourly_price", "volume_gb_month_price",
                "stop_instance", "start_instance", "modify_instance_type", "create_snapshot",
                "delete_volume", "release_address", "create_volume_from_snapshot"}
    assert set(CloudAdapter.__abstractmethods__) == expected
    for name in ["stop_instance", "start_instance", "modify_instance_type", "create_snapshot",
                 "delete_volume", "release_address", "create_volume_from_snapshot"]:
        assert "dry_run" in inspect.signature(getattr(CloudAdapter, name)).parameters


def test_get_adapter_switches_on_config():
    assert isinstance(get_adapter(start=START), SimulatedAdapter)
    cfg = load_config(env={"CLOUDOPT_AWS__ADAPTER": "boto3"})
    assert type(get_adapter(cfg)).__name__ == "Boto3Adapter"


# ---------------------------------------------------------------- inventory

def test_inventory_counts(sim, inventory):
    assert len(inventory) == 13
    prot = [i for i in inventory if i.tags.get("Environment") == "production"]
    assert len(prot) == 1
    assert all(i.state == "running" and i.instance_id.startswith("i-sim-") for i in inventory)
    vols = sim.list_volumes()
    assert len(vols) == 2 and all(v.unattached for v in vols)
    ages = sorted((sim.now() - v.create_time).days for v in vols)
    assert ages[0] < 7 < ages[1]                               # one newer, one older than 7 days
    addrs = sim.list_addresses()
    assert len(addrs) == 1 and not addrs[0].associated
    assert len(sim.list_db_instances()) == 1


def test_fixture_uses_test_vms_and_spans_classes():
    fx = load_fixture()
    test_vms = set(default_test_vms(42))
    assert len(test_vms) == 150
    vms = [r["vm_id"] for r in fx["instances"]]
    assert set(vms) <= test_vms and len(set(vms)) == 13
    counts = collections.Counter(r["class"] for r in fx["instances"] if not r["protected"])
    assert counts == {"Idle": 5, "Underutilized": 3, "Active": 4}


def test_inline_split_matches_results_json(tmp_path):
    inline = default_test_vms(42, results_dir=tmp_path)            # no JSON there -> computed
    p = get_config().results_path / "split_seed42.json"
    if p.exists():
        assert inline == sorted(json.loads(p.read_text())["test_vms"])
    assert len(inline) == 150


@pytest.mark.skipif(not (get_config().data_path / "daily.csv").exists(), reason="data/daily.csv not built")
def test_bundled_fixture_is_reproducible():
    tv = default_test_vms(42)
    assert build_fixture(tv, _prepared_daily(tv, None)) == load_fixture()


def test_types_follow_mapping_and_have_prices(inventory):
    fx = {f"i-sim-{r['vm_id']}": r for r in load_fixture()["instances"]}
    families = set()
    for i in inventory:
        r = fx[i.instance_id]
        assert i.instance_type == type_for_vm(r["cores"], r["mem_gb"])
        assert bundled_hourly_price(i.instance_type) > 0
        families.add(i.instance_type.split(".")[0])
    assert families == {"t3", "m5", "r5"}


def test_type_ladder_and_prices():
    lad = load_type_ladder()
    for fam, sizes in lad["families"].items():
        assert next_smaller(sizes[0]) is None
        for small, big in zip(sizes, sizes[1:]):
            assert next_smaller(big) == small
            assert lad["specs"][small]["memory_gb"] < lad["specs"][big]["memory_gb"]
    assert set(lad["specs"]) <= set(load_prices()["ec2_on_demand_linux_hourly"])
    assert type_for_vm(4, 15.93) == "m5.xlarge" and type_for_vm(1, 0.67) == "t3.micro"
    assert type_for_vm(8, 63.73) == "r5.2xlarge"
    assert "not fetched from the Pricing API" in load_prices()["retrieved"]
    assert bundled_volume_gb_month_price("gp3") == 0.08 and eip_idle_hourly() == 0.005


def test_vcpu_and_memory_are_trace_values(inventory):
    daily = get_config().data_path / "daily.csv"
    if not daily.exists():
        pytest.skip("data/daily.csv not built")
    d = pd.read_csv(daily)
    sim = SimulatedAdapter(start=START)
    trace_day = str(sim.to_trace_time(dt.datetime.combine(START, dt.time()) - DAY).date())
    for i in inventory[:4]:
        row = d[(d.vm_id == sim.source_vm(i.instance_id)) & (d.day == trace_day)].iloc[0]
        assert i.vcpu == int(row.cores) and i.memory_gb == pytest.approx(row.mem_gb, abs=0)


# ---------------------------------------------------------------- metrics

def test_metrics_14_days_shape_and_units(sim):
    ids = ["i-sim-3", "i-sim-102"]
    now = sim.now()
    rows = sim.get_metrics(ids, now - 14 * DAY, now)
    per = collections.Counter((r.resource_id, r.timestamp.date()) for r in rows)
    assert len({d for _, d in per}) == 14
    assert all(260 <= n <= 290 for n in per.values())
    assert 0.97 * 288 * 14 * 2 <= len(rows) <= 288 * 14 * 2
    assert all(now - 14 * DAY <= r.timestamp < now for r in rows)
    assert rows == sorted(rows, key=lambda r: (r.resource_id, r.timestamp))

    # Units: one sample checked against the raw trace (cpu %, mem %, net = rx+tx, disk = r+w in KB/s).
    r = next(x for x in rows if x.resource_id == "i-sim-102")
    raw = load_vm(102)
    s = raw.loc[raw.ts == pd.Timestamp(sim.to_trace_time(r.timestamp))].iloc[0]
    assert r.cpu_avg == r.cpu_max == pytest.approx(s.cpu_pct)
    assert r.mem_pct == pytest.approx(s.mem_pct) and 0 <= r.mem_pct <= 100
    assert r.net_kbps == pytest.approx(s.net_rx + s.net_tx)
    assert r.disk_kbps == pytest.approx(s.disk_r + s.disk_w)


def test_no_future_samples_and_advance_adds_one_day(sim):
    now = sim.now()
    assert sim.get_metrics(["i-sim-3"], now, now + 5 * DAY) == []
    before = sim.get_metrics(["i-sim-3"], now - 14 * DAY, now + 5 * DAY)
    sim.advance(1)
    assert sim.now() == now + DAY
    after = sim.get_metrics(["i-sim-3"], now - 14 * DAY, now + 5 * DAY)
    new = after[len(before):]
    assert after[:len(before)] == before
    assert 270 <= len(new) <= 290
    assert {r.timestamp.date() for r in new} == {now.date()}
    with pytest.raises(ValueError):
        sim.advance(-1)


def test_repeatable_for_same_start():
    a, b = SimulatedAdapter(start=START), SimulatedAdapter(start=START)
    assert a.list_instances() == b.list_instances()
    assert a.list_volumes() == b.list_volumes()
    w = (a.now() - 2 * DAY, a.now())
    assert a.get_metrics(["i-sim-21"], *w) == b.get_metrics(["i-sim-21"], *w)


# ---------------------------------------------------------------- actions

def state(sim, iid):
    return next(i.state for i in sim.list_instances() if i.instance_id == iid)


def test_stop_dry_run_then_real(sim):
    r = sim.stop_instance("i-sim-3", dry_run=True)
    assert r.ok and r.dry_run and r.error_code == "DryRunOperation"
    assert sim._instances["i-sim-3"].state == "running"
    r = sim.stop_instance("i-sim-3", dry_run=False)
    assert r.ok and not r.dry_run and r.details["previous_state"] == "running"
    assert state(sim, "i-sim-3") == "stopped"


def test_stopped_instance_reports_no_new_metrics_until_started(sim):
    sim.stop_instance("i-sim-3", dry_run=False)
    t0 = sim.now()
    sim.advance(1)
    assert sim.get_metrics(["i-sim-3"], t0, sim.now()) == []
    assert sim.get_metrics(["i-sim-21"], t0, sim.now())             # others keep reporting
    assert sim.start_instance("i-sim-3", dry_run=False).ok
    t1 = sim.now()
    sim.advance(hours=6)
    rows = sim.get_metrics(["i-sim-3"], t0, sim.now())
    assert rows and all(r.timestamp >= t1 for r in rows)
    assert state(sim, "i-sim-3") == "running"


def test_modify_requires_stopped(sim):
    r = sim.modify_instance_type("i-sim-102", "m5.large", dry_run=False)
    assert not r.ok and r.error_code == "IncorrectInstanceState"
    sim.stop_instance("i-sim-102", dry_run=False)
    assert sim.modify_instance_type("i-sim-102", "m5.large", dry_run=True).ok
    assert sim._instances["i-sim-102"].instance_type == "m5.xlarge"
    r = sim.modify_instance_type("i-sim-102", "m5.large", dry_run=False)
    assert r.ok and r.details["previous_type"] == "m5.xlarge"
    assert next(i for i in sim.list_instances() if i.instance_id == "i-sim-102").instance_type == "m5.large"
    assert not sim.modify_instance_type("i-sim-102", "x9.huge", dry_run=False).ok


def test_snapshot_then_delete_volume(sim):
    assert sim.create_snapshot("vol-sim-0001", dry_run=True).ok and sim.snapshots == {}
    r = sim.create_snapshot("vol-sim-0001", dry_run=False, description="before delete")
    assert r.ok and r.details["snapshot_id"] == "snap-sim-0001" and r.details["state"] == "completed"
    assert sim.snapshots["snap-sim-0001"]["size_gb"] == 100
    assert sim.delete_volume("vol-sim-0001", dry_run=True).ok
    assert len(sim.list_volumes()) == 2
    assert sim.delete_volume("vol-sim-0001", dry_run=False).ok
    assert [v.volume_id for v in sim.list_volumes()] == ["vol-sim-0002"]
    r = sim.delete_volume("vol-sim-0001", dry_run=True)
    assert not r.ok and r.error_code == "InvalidVolume.NotFound"


def test_release_address(sim):
    assert sim.release_address("eipalloc-sim-0001", dry_run=True).ok
    assert len(sim.list_addresses()) == 1
    assert sim.release_address("eipalloc-sim-0001", dry_run=False).ok
    assert sim.list_addresses() == []


def test_denied_action_fails_dry_run_and_calls_are_recorded(sim):
    sim.denied_actions.add("stop_instance")
    r = sim.stop_instance("i-sim-3", dry_run=True)
    assert not r.ok and r.error_code == "UnauthorizedOperation"
    assert sim.calls == [("stop_instance", "i-sim-3", True)]
    assert not sim.stop_instance("i-sim-404", dry_run=True).ok


def test_list_results_are_copies(sim):
    v = sim.list_volumes()[0]
    v.state = "in-use"
    assert sim.list_volumes()[0].state == "available"
    assert dataclasses.is_dataclass(v)


def test_restore_volume_from_snapshot(sim):
    snap = sim.create_snapshot("vol-sim-0001", dry_run=False).details["snapshot_id"]
    sim.delete_volume("vol-sim-0001", dry_run=False)
    r = sim.create_volume_from_snapshot(snap, "us-east-1a", "gp3", dry_run=True)
    assert r.ok and r.error_code == "DryRunOperation" and len(sim.list_volumes()) == 1
    r = sim.create_volume_from_snapshot(snap, "us-east-1a", "gp3", dry_run=False)
    assert r.ok and r.details["volume_id"] == "vol-sim-r001"
    v = next(v for v in sim.list_volumes() if v.volume_id == "vol-sim-r001")
    assert v.size_gb == 100 and v.unattached and v.create_time == sim.now()
    assert v.tags["cloudopt:restored-from"] == snap
    r = sim.create_volume_from_snapshot("snap-nope", "us-east-1a", dry_run=True)
    assert not r.ok and r.error_code == "InvalidSnapshot.NotFound"


def test_state_export_import_roundtrip(sim):
    sim.stop_instance("i-sim-102", dry_run=False)
    sim.modify_instance_type("i-sim-102", "m5.large", dry_run=False)
    sim.create_snapshot("vol-sim-0001", dry_run=False)
    sim.delete_volume("vol-sim-0001", dry_run=False)
    sim.release_address("eipalloc-sim-0001", dry_run=False)
    sim.advance(2)
    state = json.loads(json.dumps(sim.export_state()))          # must be JSON-able
    other = SimulatedAdapter.from_state(state)
    assert other.now() == sim.now() and other.offset == sim.offset
    assert other.list_instances() == sim.list_instances()
    assert other.list_volumes() == sim.list_volumes() and other.list_addresses() == []
    assert other.snapshots == sim.snapshots
    w = (sim.now() - 3 * DAY, sim.now())
    assert other.get_metrics(["i-sim-102"], *w) == sim.get_metrics(["i-sim-102"], *w)
    with pytest.raises(ValueError):
        SimulatedAdapter(start=START + DAY).import_state(state)


def test_aligned_start_keeps_weekdays():
    for d in [dt.date(2026, 11, 15), dt.date(2026, 11, 19), dt.date(2026, 11, 21)]:
        a = aligned_start(d)
        assert a <= d < a + 7 * DAY
        s = SimulatedAdapter(start=a)
        assert s.offset.days % 7 == 0
        assert s.to_trace_time(dt.datetime.combine(a, dt.time())).weekday() == a.weekday()
    assert aligned_start(dt.date(2026, 11, 19)) == dt.date(2026, 11, 15)
