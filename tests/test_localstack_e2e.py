"""T4.5-LocalStack (AC-4.6): the real Boto3 code path end to end against an AWS-compatible
emulator -- moto's ``ThreadedMotoServer`` on a free local port, the same engine LocalStack
uses for EC2 -- with no AWS account and no real credentials.

seed (instances, volume, EIP, 14 days of CloudWatch metrics replayed from the bundled
Bitbrains extract) -> collect -> analyse -> recommend -> approve -> execute a stop (DryRun
first, then real) -> instance ``stopped`` in the emulator -> undo -> ``running`` again,
plus the read-only smoke script.

The platform clock is pinned (``adapter.now``) so the replayed window, and therefore the
predictions, are the same on every day the test runs; everything else is the production
path (``get_adapter`` with ``aws.adapter: boto3`` + ``aws.endpoint_url``).
"""
import datetime as dt
import importlib.util
import logging
import socket
from pathlib import Path

import pytest

pytest.importorskip("moto")
try:
    from moto.server import ThreadedMotoServer
except Exception as e:                                  # flask / flask_cors missing: moto[server] not installed
    pytest.skip(f"moto server not available ({e}); pip install 'moto[server]'", allow_module_level=True)

from cloudopt.aws import get_adapter  # noqa: E402
from cloudopt.aws.localstack_seed import SEED_VM_IDS, Seeder  # noqa: E402
from cloudopt.config import DEFAULT_CONFIG_PATH, load_config  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PIN = dt.datetime(2026, 11, 19, 9, 45)                  # platform clock for the whole run (naive UTC)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def endpoint():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = _free_port()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    yield f"http://127.0.0.1:{port}"
    server.stop()


@pytest.fixture(autouse=True)
def no_real_credentials(monkeypatch, tmp_path_factory):
    """No credentials anywhere -> the adapter must fall back to the emulator's test/test."""
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_SECURITY_TOKEN",
              "AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    empty = tmp_path_factory.mktemp("awscfg")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(empty / "credentials"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(empty / "config"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


@pytest.fixture
def cfg(endpoint):
    return load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_AWS__ADAPTER": "boto3",
                                                 "CLOUDOPT_AWS__ENDPOINT_URL": endpoint,
                                                 "CLOUDOPT_DB__URL": "sqlite://"})


def _state(adapter, iid: str) -> str:
    r = adapter.client("ec2").describe_instances(InstanceIds=[iid])
    return r["Reservations"][0]["Instances"][0]["State"]["Name"]


def test_seed_collect_analyse_recommend_execute_undo(cfg, endpoint, db_engine, bundle):
    from db.models import ActionLog, Prediction, Recommendation, Resource
    from engine import service

    # ------------------------------------------------------------------ seed (+ idempotent re-run)
    seeder = Seeder(endpoint, region=cfg.aws.region)
    assert seeder.adapter.session.get_credentials().access_key == "test"     # dummy creds, endpoint only
    first = seeder.seed(now=PIN, source="bundled")
    assert first["replay_start_day"] == "2026-11-15"                          # aligned_start(2026-11-19)
    assert all(v["created"] for v in first["instances"].values())
    assert first["volume"]["created"] and first["address"]["created"]
    assert first["metrics"]["source"].startswith("bundled")
    per = first["metrics"]["per_instance"]
    assert len(per) == 6 and min(per.values()) >= 13 * 288 * 5              # >= 13 days x 5 metrics
    again = seeder.seed(now=PIN, source="bundled")
    assert not any(v["created"] for v in again["instances"].values())
    assert not again["volume"]["created"] and not again["address"]["created"]
    assert again["metrics"]["datapoints"] == 0                                # nothing pushed twice
    ids = {int(vm): v["instance_id"] for vm, v in first["instances"].items()}
    protected_id = ids[101]

    # ------------------------------------------------------------------ platform on the boto3 adapter
    adapter = get_adapter(cfg)
    assert type(adapter).__name__ == "Boto3Adapter"
    assert adapter.endpoint_url == endpoint and adapter.metric_chunk_hours == 1.0
    adapter.now = lambda: PIN                                                 # pinned platform clock
    rt = service.configure(cfg, adapter=adapter, engine=db_engine, bundle=bundle, persist=False)
    try:
        assert not rt.simulated
        c = service.run_collect()
        assert c["resources"]["ec2"] == 6 and c["resources"]["eip"] == 1 and c["resources"]["rds"] == 0
        assert c["new_metrics"] >= 6 * 13 * 288
        assert set(c["price_sources"].values()) == {"bundled"}                 # Pricing API not emulated
        again_c = service.run_collect()
        assert again_c["new_metrics"] == 0                                    # idempotent collection

        d = service.run_daily()
        assert d["run_date"] == "2026-11-19"
        with service.session() as s:
            preds = {p.resource_id: p for p in s.query(Prediction).filter(Prediction.run_date == PIN.date())}
            for vm, iid in ids.items():
                p = preds[iid]
                assert p.predicted_state.value != "collecting", vm
                assert p.n_valid_days >= 12 and 0 < p.confidence <= 1
            recs = s.query(Recommendation).all()
            by_res = {r.resource_id: r for r in recs}
            actionable = [r for r in recs if r.action.value != "monitor"]
            assert actionable                                                 # at least one action
            assert protected_id not in by_res                                 # protected: no recommendation
            assert protected_id in d["recommendations"]["protected"]
            assert s.get(Resource, protected_id).protected
            assert by_res[first["address"]["allocation_id"]].action.value == "release_address"
            stop = by_res[ids[85]]
            assert stop.action.value == "stop_instance" and stop.confidence >= bundle.tau
            stop_id = stop.id

        # -------------------------------------------------------------- approve -> execute (DryRun first)
        assert service.approve(stop_id, by="Ram")["ok"]
        out = service.execute(stop_id, by="Ram")
        assert out["ok"], out
        steps = out["action"]["undo_info"]["steps"]
        assert [(x["step"], x["dry_run"], x["ok"]) for x in steps] == [
            ("stop_instance", True, True), ("stop_instance", False, True)]
        assert steps[0]["error_code"] == "DryRunOperation"                    # moto honours DryRun
        assert _state(adapter, ids[85]) == "stopped"                          # changed in the emulator
        assert _state(adapter, protected_id) == "running"

        # -------------------------------------------------------------- undo
        u = service.undo(out["action"]["id"], by="Ram")
        assert u["ok"], u
        assert _state(adapter, ids[85]) == "running"
        with service.session() as s:
            log = s.get(ActionLog, out["action"]["id"])
            assert log.undone_by == "Ram" and s.get(Resource, ids[85]).state == "running"
            assert s.get(Recommendation, stop_id).status.value == "undone"
    finally:
        service.reset_runtime()


def test_smoke_script_is_read_only(endpoint):
    spec = importlib.util.spec_from_file_location("aws_smoke", ROOT / "scripts" / "aws_smoke.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    seeder = Seeder(endpoint)
    seeder.seed(now=PIN, source="bundled")                 # no-op if the first test already seeded
    before = {i["InstanceId"]: i["State"]["Name"] for vm, i in seeder.seeded_instances().items()}
    o = mod.smoke(endpoint_url=endpoint, now=PIN)
    assert len(o["instances"]) >= len(SEED_VM_IDS)
    assert any(v["unattached"] for v in o["volumes"]) and any(not a["associated"] for a in o["addresses"])
    assert o["cpu_last_hour"]["samples"] == 12             # one hour of 5-minute points
    assert o["price"]["source"] == "bundled" and o["price"]["usd_per_hour"] > 0
    assert "Pricing API is not emulated" in mod.render(o)
    after = {i["InstanceId"]: i["State"]["Name"] for vm, i in seeder.seeded_instances().items()}
    assert after == before


def test_seed_refuses_real_aws():
    with pytest.raises(ValueError, match="endpoint"):
        Seeder("", region="us-east-1")
