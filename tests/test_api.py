"""T6.1: REST API (AC-6.1, AC-6.2, AC-7.4) through FastAPI's TestClient on a fresh seeded
SQLite file DB with the simulated adapter on a fixed start day (demo --fast-forward 3)."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from conftest import needs_data

ALIGNED = dt.date(2026, 11, 15)
H = 730


def rate() -> float:
    """Rupees per dollar of the running API (config.yaml display.usd_to_inr; display currency INR)."""
    from engine import service
    return service.get_runtime().cfg.display.usd_to_inr


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """demo --fast-forward 3 into a tmp DB (simulated clock ends on 2026-11-18)."""
    from cloudopt.config import load_config
    from db.init import init_db
    from engine import service
    url = f"sqlite:///{tmp_path_factory.mktemp('api') / 'api.db'}"
    cfg = load_config(env={"CLOUDOPT_DB__URL": url})
    init_db(url, drop=True)
    service.configure(cfg, start=ALIGNED, fresh=True, persist=False)
    service.run_collect()
    service.run_daily()
    for _ in range(3):
        service.run_daily(advance_days=1, collect=True)
    yield cfg
    service.reset_runtime()


@pytest.fixture(scope="module")
def client(seeded):
    from api.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def empty_client(tmp_path):
    """An unseeded DB: endpoints that do not need data."""
    from cloudopt.config import load_config
    from engine import service
    from api.main import app
    cfg = load_config(env={"CLOUDOPT_DB__URL": f"sqlite:///{tmp_path / 'empty.db'}"})
    service.configure(cfg, start=ALIGNED, fresh=True, persist=False)
    with TestClient(app) as c:
        yield c
    service.reset_runtime()


def sql(q, **kw):
    from engine import service
    with service.session() as s:
        return s.execute(text(q), kw).all()


def sql_costs():
    """Monthly cost and waste straight from SQL (AC-5.4 formulas), as of the latest run."""
    latest = sql("select max(run_date) from predictions")[0][0]
    total = sql(f"""select coalesce(sum(case
        when type='ec2' and state='running' then hourly_price*{H}
        when type='ebs' and state not in ('deleted') then size_gb*gb_month_price
        when type in ('eip','rds') and state not in ('released','terminated') then hourly_price*{H}
        else 0 end),0) from resources""")[0][0]
    waste = sql(f"""select coalesce(sum(case
        when r.type='ec2' and r.state='running' then r.hourly_price*{H}*(case p.predicted_state
             when 'idle' then 1.0 when 'underutilized' then 0.5 else 0 end)
        when r.type='ebs' and r.state='available' then r.size_gb*r.gb_month_price
        when r.type='eip' and r.state='unassociated' then r.hourly_price*{H}
        else 0 end),0)
        from resources r left join predictions p on p.resource_id=r.id and p.run_date=:d""", d=latest)[0][0]
    potential = sql("""select coalesce(sum(est_monthly_saving),0) from recommendations
                       where status='open' and action!='monitor'""")[0][0]
    return total, waste, potential


# ============================================================================ no data needed

def test_docs_openapi_and_health(empty_client):
    assert empty_client.get("/docs").status_code == 200
    spec = empty_client.get("/openapi.json").json()
    paths = set(spec["paths"])
    for p in ["/api/summary", "/api/resources", "/api/resources/{resource_id}",
              "/api/resources/{resource_id}/metrics", "/api/recommendations",
              "/api/recommendations/{rec_id}/approve", "/api/recommendations/{rec_id}/reject",
              "/api/recommendations/{rec_id}/execute", "/api/actions", "/api/actions/{action_id}/undo",
              "/api/jobs/collect", "/api/jobs/analyse", "/api/jobs/advance", "/api/model", "/api/health"]:
        assert p in paths, p
    h = empty_client.get("/api/health").json()
    assert h["status"] == "ok" and h["simulated"] and h["db_backend"] == "sqlite"
    assert h["clock"] == "2026-11-15T00:00:00"


def test_model_returns_tables_a_to_d(empty_client):
    m = empty_client.get("/api/model").json()
    a = {r["method"]: r for r in m["tables"]["A"]}
    assert {"Majority class", "Threshold rule (rule_label)", "Random Forest"} <= set(a)
    assert a["Random Forest"]["chosen"] is True and 0.5 < a["Random Forest"]["test_accuracy"] < 1
    assert [r["seed"] for r in m["tables"]["B"]][:5] == ["42", "1", "2", "3", "4"] or \
        [r["seed"] for r in m["tables"]["B"]][:5] == [42, 1, 2, 3, 4]
    taus = [r["tau"] for r in m["tables"]["C"]]
    assert taus == [0.0, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95]
    assert m["tables"]["C"][0]["coverage"] == 1.0
    assert len(m["tables"]["D"]) == 3 and all("dangerous_stops" in r for r in m["tables"]["D"])
    assert len(m["tables"]["D_by_week"]) == 12
    # F24: Table D stays in USD as computed (results/ untouched) and gets rupee twins at the rate
    import pandas as pd
    from cloudopt.config import PROJECT_ROOT
    csv = pd.read_csv(PROJECT_ROOT / "results" / "table_d_cost.csv")
    r = m["money"]["usd_to_inr"]
    assert m["money"]["currency"] == "INR" and m["money"]["symbol"] == "\u20b9" and m["money"]["study_currency"] == "USD"
    assert m["money"]["price_per_vcpu_hour_usd"] == 0.048
    assert m["money"]["price_per_vcpu_hour_inr"] == round(0.048 * r, 4)
    for row, (_, c) in zip(m["tables"]["D"], csv.iterrows()):
        for k in ("bill", "oracle_waste", "claimed_savings", "correct_savings"):
            assert row[k] == pytest.approx(c[k], abs=1e-9)                  # USD as computed
            assert row[f"{k}_inr"] == round(float(c[k]) * r, 2)             # converted once
    assert all("bill_inr" in w for w in m["tables"]["D_by_week"])
    point3 = m["interpretation"][2]
    assert "\u20b9" in point3 and " / US$" in point3 and "$" in m["interpretation_markdown"]
    import re
    for usd_text in re.findall(r" / US\$([\d,]+\.\d\d)", point3):
        from cloudopt.money import format_inr
        assert format_inr(float(usd_text.replace(",", "")) * r) + f" / US${usd_text}" in point3
    assert [r["class"] for r in m["per_class"]][:3] == ["Idle", "Underutilized", "Active"]
    assert m["model_choice"]["chosen_model"] == "Random Forest"
    assert m["thresholds"]["tau"] == 0.8
    assert len(m["interpretation"]) == 4 and m["interpretation"][0].startswith("**Raw accuracy.**")
    assert len(m["feature_importance"]) == 20
    for k in ("fig1", "fig2", "fig3"):
        r = empty_client.get(m["figures"][k])
        assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"


def test_static_results_only_serves_pngs(empty_client):
    assert empty_client.get("/static/results/summary.md").status_code == 404
    r = empty_client.get("/static/results/models/model.joblib")     # not via the SPA fallback either
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert empty_client.get("/static/results/..%2Fconfig.yaml").status_code == 404


def test_cors_allows_vite_origin(empty_client):
    r = empty_client.options("/api/summary", headers={"Origin": "http://localhost:5173",
                                                      "Access-Control-Request-Method": "GET"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    r = empty_client.options("/api/summary", headers={"Origin": "http://evil.example",
                                                      "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers


def test_spa_fallback_after_api(empty_client, tmp_path, monkeypatch):
    import api.main as main
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(main, "DASHBOARD_DIST", dist)
    for path in ["/", "/resources", "/model", "/recommendations/12"]:
        r = empty_client.get(path)
        assert r.status_code == 200 and "id=root" in r.text, path
    assert empty_client.get("/assets/app.js").text == "console.log(1)"
    r = empty_client.get("/api/does-not-exist")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert empty_client.get("/api/health").json()["dashboard_built"] is True
    assert empty_client.get("/../config.yaml").status_code in (200, 404)
    assert "tunable" not in empty_client.get("/..%2Fconfig.yaml").text


def test_not_built_dashboard_says_so(empty_client, tmp_path, monkeypatch):
    import api.main as main
    monkeypatch.setattr(main, "DASHBOARD_DIST", tmp_path / "nothing")
    r = empty_client.get("/")
    assert r.status_code == 404 and "npm run build" in r.json()["message"]


def test_advance_refused_without_simulator(empty_client, monkeypatch):
    from engine import service
    monkeypatch.setattr(type(service.get_runtime()), "simulated", property(lambda self: False))
    r = empty_client.post("/api/jobs/advance")
    assert r.status_code == 409 and r.json()["code"] == "not_simulated"


# ============================================================================ seeded demo DB

@needs_data
def test_summary_totals_equal_sql_sums(client):
    s = client.get("/api/summary").json()
    total, waste, potential = sql_costs()                   # USD, as stored
    R = rate()
    assert (s["currency"], s["symbol"], s["usd_to_inr"]) == ("INR", "\u20b9", R)
    assert s["monthly_cost"] == pytest.approx(total * R, abs=0.01)
    assert s["waste_cost"] == pytest.approx(waste * R, abs=0.01)
    assert s["potential_saving"] == pytest.approx(potential * R, abs=0.01)
    assert s["as_of"] == "2026-11-18" and s["simulated"]
    assert s["resource_counts"] == {"ec2": 13, "ebs": 2, "eip": 1, "rds": 1}
    n_latest = sql("select count(*) from predictions where run_date='2026-11-18'")[0][0]
    assert sum(s["state_counts"].values()) == sum(s["predicted_state_counts"].values()) == n_latest
    assert set(s["state_counts"]) <= {"idle", "underutilized", "active", "collecting", "unknown"}
    assert [c["day"] for c in s["cost_history"]] == ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18"]
    db_hist = sql("select total_cost, waste_cost from cost_history order by day")
    assert [c["total_cost"] for c in s["cost_history"]] == [round(t * R, 2) for t, _ in db_hist]
    assert [c["waste_cost"] for c in s["cost_history"]] == [round(w * R, 2) for _, w in db_hist]
    assert s["latest_run_date"] == "2026-11-18" and s["last_runs"]["latest_metric"].startswith("2026-11-17T23:")
    assert s["open_recommendations"] == sql("select count(*) from recommendations where status='open'")[0][0]


@needs_data
def test_resources_fields_and_filters(client):
    rows = client.get("/api/resources").json()
    assert len(rows) == 17
    by_id = {r["id"]: r for r in rows}
    i85 = by_id["i-sim-85"]
    assert i85["type"] == "ec2" and i85["instance_type"] == "t3.large" and i85["vcpu"] == 2
    assert i85["predicted_state"] == "idle" and 0.8 <= i85["confidence"] <= 1
    assert i85["currency"] == "INR" and i85["recommendation"]["currency"] == "INR"
    assert i85["monthly_cost"] == pytest.approx(i85["hourly_price"] * H, abs=0.01)     # both in rupees
    assert i85["waste_cost"] == pytest.approx(i85["monthly_cost"], abs=0.01)
    assert i85["cpu_avg_7d"] is not None and i85["mem_avg_7d"] is not None
    avg = sql("""select avg(cpu_avg) from metrics where resource_id='i-sim-85'
                 and timestamp >= '2026-11-11 00:00:00' and timestamp < '2026-11-18 00:00:00'""")[0][0]
    assert i85["cpu_avg_7d"] == pytest.approx(avg, abs=0.01)
    assert i85["recommendation"]["action"] == "stop_instance"
    assert "protected" in by_id["i-sim-101"]["flags"] and by_id["i-sim-101"]["protected"]
    assert "unattached" in by_id["vol-sim-0001"]["flags"]
    assert by_id["vol-sim-0001"]["current_state"] == "idle" and by_id["vol-sim-0001"]["confidence"] == 1.0

    ec2 = client.get("/api/resources", params={"type": "ec2"}).json()
    assert len(ec2) == 13 and all(r["type"] == "ec2" for r in ec2)
    idle = client.get("/api/resources", params={"predicted_state": "idle"}).json()
    assert idle and all(r["predicted_state"] == "idle" for r in idle)
    cur = client.get("/api/resources", params={"state": "active,underutilized"}).json()
    assert cur and all(r["current_state"] in ("active", "underutilized") for r in cur)
    both = client.get("/api/resources", params={"type": "ebs,eip"}).json()
    assert {r["type"] for r in both} == {"ebs", "eip"} and len(both) == 3
    assert client.get("/api/resources", params={"lifecycle": "running", "type": "ec2"}).json() == ec2


@needs_data
def test_resource_detail_and_metrics(client):
    d = client.get("/api/resources/i-sim-85").json()
    assert [p["run_date"] for p in d["predictions"]] == ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18"]
    assert len(d["daily"]) == 14 and d["daily"][-1]["day"] == "2026-11-17"
    assert d["recommendations"][0]["action"] == "stop_instance"
    m = client.get("/api/resources/i-sim-85/metrics", params={"days": 14}).json()
    assert m["resolution"] == "hour" and len(m["points"]) == 14 * 24
    assert m["points"][0]["t"] == "2026-11-04T00:00:00" and m["points"][-1]["t"] == "2026-11-17T23:00:00"
    assert all(p["cpu_avg"] is not None for p in m["points"])
    raw = client.get("/api/resources/i-sim-85/metrics", params={"days": 1, "resolution": "raw"}).json()
    assert 250 <= len(raw["points"]) <= 288                 # 5-minute samples (the trace has gaps)
    first_hour = [p["cpu_avg"] for p in raw["points"] if p["t"].startswith("2026-11-17T00")]
    hourly0 = sum(first_hour) / len(first_hour)
    m1 = client.get("/api/resources/i-sim-85/metrics", params={"days": 1}).json()
    assert m1["points"][0]["cpu_avg"] == pytest.approx(hourly0, abs=1e-3)
    assert client.get("/api/resources/nope").status_code == 404
    assert client.get("/api/resources/nope/metrics").json()["code"] == "not_found"
    assert client.get("/api/resources/i-sim-85/metrics", params={"days": 0}).status_code == 422


@needs_data
def test_recommendations_sorted_and_filtered(client):
    recs = client.get("/api/recommendations").json()
    savings = [r["est_monthly_saving"] for r in recs]
    assert savings == sorted(savings, reverse=True)
    assert recs[0]["resource_id"] == "i-sim-85" and recs[0]["risk"] == "medium" and recs[0]["executable"]
    assert all("i-sim-101" != r["resource_id"] for r in recs)            # protected: no recommendation
    no_mon = client.get("/api/recommendations", params={"include_monitor": "false"}).json()
    assert no_mon and all(r["action"] != "monitor" for r in no_mon)
    assert {r["action"] for r in no_mon} == {"stop_instance", "snapshot_delete", "release_address"}
    assert client.get("/api/recommendations", params={"status": "done"}).json() == []
    stops = client.get("/api/recommendations", params={"action": "stop_instance"}).json()
    assert stops and all(r["action"] == "stop_instance" for r in stops)


def _rec(client, resource_id, action):
    return next(r for r in client.get("/api/recommendations").json()
                if r["resource_id"] == resource_id and r["action"] == action)


@needs_data
def test_approve_execute_undo_round_trip_restores_state(client):
    before = client.get("/api/summary").json()
    rec = _rec(client, "i-sim-85", "stop_instance")
    rid = rec["id"]

    r = client.post(f"/api/recommendations/{rid}/execute", json={"by": "Ram"})
    assert r.status_code == 409 and r.json()["code"] == "not_approved"

    r = client.post(f"/api/recommendations/{rid}/approve", json={"by": "Ram"})
    assert r.status_code == 200 and r.json()["recommendation"]["status"] == "approved"
    assert r.json()["recommendation"]["decided_by"] == "Ram"
    assert client.post(f"/api/recommendations/{rid}/approve", json={"by": "Ram"}).status_code == 409

    r = client.post(f"/api/recommendations/{rid}/execute", json={"by": "Ram"})
    assert r.status_code == 200, r.text
    x = r.json()
    assert x["ok"] and x["recommendation"]["status"] == "done" and x["action"]["result"] == "success"
    assert x["action"]["dry_run_ok"] is True and x["action"]["previous_state"]["state"] == "running"

    res = client.get("/api/resources/i-sim-85").json()
    assert res["state"] == "stopped" and res["monthly_cost"] == 0 and "stopped" in res["flags"]
    after = client.get("/api/summary").json()
    # three amounts each rounded to the paisa: allow 0.02
    assert after["monthly_cost"] == pytest.approx(before["monthly_cost"] - rec["est_monthly_saving"], abs=0.02)
    assert after["executed_monthly_saving"] == pytest.approx(rec["est_monthly_saving"], abs=0.01)
    assert after["potential_saving"] == pytest.approx(before["potential_saving"] - rec["est_monthly_saving"],
                                                      abs=0.02)
    assert x["currency"] == x["action"]["currency"] == x["recommendation"]["currency"] == "INR"

    actions = client.get("/api/actions").json()
    a = actions[0]
    assert a["resource_id"] == "i-sim-85" and a["action"] == "stop_instance"
    assert a["executed_by"] == "Ram" and a["approved_by"] == "Ram" and a["undo_supported"]
    assert a["undone_at"] is None

    r = client.post(f"/api/actions/{a['id']}/undo", json={"by": "Ram"})
    assert r.status_code == 200 and r.json()["action"]["undone_by"] == "Ram"
    res = client.get("/api/resources/i-sim-85").json()
    assert res["state"] == "running" and res["monthly_cost"] == pytest.approx(rec["est_monthly_saving"], abs=0.01)
    assert client.get("/api/summary").json()["monthly_cost"] == pytest.approx(before["monthly_cost"], abs=0.02)
    assert _rec(client, "i-sim-85", "stop_instance")["status"] == "undone"
    r = client.post(f"/api/actions/{a['id']}/undo", json={"by": "Ram"})
    assert r.status_code == 409 and r.json()["code"] == "already_undone"


@needs_data
def test_error_codes(client):
    assert client.post("/api/recommendations/99999/approve", json={"by": "Ram"}).json()["code"] == "not_found"
    assert client.post("/api/recommendations/99999/approve", json={"by": "Ram"}).status_code == 404
    assert client.post("/api/recommendations/99999/reject", json={"by": "Ram"}).status_code == 404
    assert client.post("/api/recommendations/99999/execute", json={"by": "Ram"}).status_code == 404
    assert client.post("/api/actions/99999/undo", json={"by": "Ram"}).status_code == 404
    assert client.post("/api/recommendations/1/approve", json={"by": ""}).status_code == 422

    # monitor can be neither approved nor executed, only rejected
    from db.models import ActionType, Recommendation, RecommendationStatus
    from engine import service
    mon = next(r for r in client.get("/api/recommendations", params={"status": "open"}).json()
               if r["action"] == "monitor")
    assert not mon["executable"]
    r = client.post(f"/api/recommendations/{mon['id']}/approve", json={"by": "Ram"})
    assert r.status_code == 409 and r.json()["code"] == "not_executable"
    with service.session() as s:                       # forced past approve: execute still refuses
        s.get(Recommendation, mon["id"]).status = RecommendationStatus.APPROVED
    r = client.post(f"/api/recommendations/{mon['id']}/execute", json={"by": "Ram"})
    assert r.status_code == 409 and r.json()["code"] == "not_executable"
    r = client.post(f"/api/recommendations/{mon['id']}/reject", json={"by": "Ram"})
    assert r.status_code == 200 and r.json()["recommendation"]["status"] == "rejected"
    assert client.post(f"/api/recommendations/{mon['id']}/reject", json={"by": "Ram"}).status_code == 409

    # a recommendation forced onto the protected instance is refused
    with service.session() as s:
        rec = Recommendation(resource_id="i-sim-101", action=ActionType.STOP_INSTANCE,
                             status=RecommendationStatus.APPROVED, est_monthly_saving=1.0)
        s.add(rec)
        s.flush()
        pid = rec.id
    r = client.post(f"/api/recommendations/{pid}/execute", json={"by": "Ram"})
    assert r.status_code == 409 and r.json()["code"] == "protected"

    # EIP release cannot be undone
    eip = _rec(client, "eipalloc-sim-0001", "release_address")
    client.post(f"/api/recommendations/{eip['id']}/approve", json={"by": "Ram"})
    x = client.post(f"/api/recommendations/{eip['id']}/execute", json={"by": "Ram"}).json()
    assert x["ok"] and not x["action"]["undo_supported"]
    r = client.post(f"/api/actions/{x['action']['id']}/undo", json={"by": "Ram"})
    assert r.status_code == 409 and r.json()["code"] == "unsupported"


@needs_data
def test_execute_failure_is_422_with_log(client, monkeypatch):
    from cloudopt.aws.types import ActionResult
    from engine import service
    vol = _rec(client, "vol-sim-0001", "snapshot_delete")
    client.post(f"/api/recommendations/{vol['id']}/approve", json={"by": "Ram"})
    adapter = service.get_runtime().adapter
    monkeypatch.setattr(adapter, "create_snapshot",
                        lambda volume_id, dry_run=True, description="": ActionResult(
                            action="create_snapshot", resource_id=volume_id, dry_run=dry_run, ok=False,
                            message="simulated outage"))
    r = client.post(f"/api/recommendations/{vol['id']}/execute", json={"by": "Ram"})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "dry_run_failed" and body["action"]["result"] == "dry_run_failed"
    assert body["recommendation"]["status"] == "failed"
    assert client.get("/api/resources/vol-sim-0001").json()["state"] == "available"


@needs_data
def test_jobs_collect_analyse_advance_and_realised_saving(client):
    r = client.post("/api/jobs/collect")
    assert r.status_code == 200 and r.json()["result"]["new_metrics"] == 0
    r = client.post("/api/jobs/analyse").json()
    assert r["job"] == "analyse" and r["result"]["run_date"] == "2026-11-18"
    assert "predictions" not in r["result"]

    # execute the volume snapshot-delete (re-approved after the failure above), then advance a day
    vol = _rec(client, "vol-sim-0001", "snapshot_delete")
    client.post(f"/api/recommendations/{vol['id']}/approve", json={"by": "Ram"})
    x = client.post(f"/api/recommendations/{vol['id']}/execute", json={"by": "Ram"}).json()
    assert x["ok"], x
    assert client.get("/api/resources/vol-sim-0001").json()["state"] == "deleted"
    r = client.post("/api/jobs/advance").json()
    assert r["job"] == "advance" and r["clock"] == "2026-11-19T00:00:00"
    assert r["result"]["run_date"] == "2026-11-19" and r["result"]["collect"]["new_metrics"] > 0
    s = client.get("/api/summary").json()
    assert s["as_of"] == "2026-11-19" and s["cost_history"][-1]["day"] == "2026-11-19"
    done = [r for r in client.get("/api/recommendations", params={"status": "done"}).json()]
    assert {r["resource_id"] for r in done} == {"vol-sim-0001", "eipalloc-sim-0001"}
    # both were executed on 2026-11-18 00:00 (simulated); one simulated day later = 24 h pro-rated
    assert s["realised_saving"] == pytest.approx(sum(r["est_monthly_saving"] for r in done) * 24 / H, abs=0.01)
    assert s["executed_monthly_saving"] == pytest.approx(sum(r["est_monthly_saving"] for r in done), abs=0.02)
    R = rate()
    db = sql("select total_cost, potential_saving from cost_history where day='2026-11-19'")[0]
    assert r["result"]["currency"] == "INR"
    assert r["result"]["cost"]["total_cost"] == round(db[0] * R, 2)
    assert r["result"]["cost"]["potential_saving"] == round(db[1] * R, 2)
    assert client.get("/api/health").json()["clock"] == "2026-11-19T00:00:00"


# ============================================================================ display currency (F24)

@needs_data
def test_money_is_converted_exactly_once(client):
    """Through the API, every amount equals the stored USD value times the rate, once."""
    from engine import cost, service
    R = rate()
    assert R != 1.0
    rt = service.get_runtime()
    with service.session(rt) as s_:
        usd = {x["resource_id"]: x for x in cost.resource_costs(s_, rt.now().date(), rt.cfg)}
    prices = dict(sql("select id, hourly_price from resources"))
    for row in client.get("/api/resources").json():
        u = usd[row["id"]]
        assert row["monthly_cost"] == round(u["monthly_cost"] * R, 2), row["id"]
        assert row["waste_cost"] == round(u["waste_cost"] * R, 2), row["id"]
        if prices[row["id"]] is not None:
            assert row["hourly_price"] == round(prices[row["id"]] * R, 6)
            assert row["hourly_price"] != round(prices[row["id"]] * R * R, 6)          # not twice
        if row["recommendation"]:
            db = sql("select est_monthly_saving from recommendations where id=:i", i=row["recommendation"]["id"])
            assert row["recommendation"]["est_monthly_saving"] == round(db[0][0] * R, 2)
    stored = dict(sql("select id, est_monthly_saving from recommendations"))
    for rec in client.get("/api/recommendations").json():
        assert rec["est_monthly_saving"] == round(stored[rec["id"]] * R, 2)
    detail = client.get("/api/resources/i-sim-85").json()
    assert all(r["est_monthly_saving"] == round(stored[r["id"]] * R, 2) for r in detail["recommendations"])
    for a in client.get("/api/actions").json():
        if a["recommendation_id"] in stored:
            assert a["est_monthly_saving"] == round(stored[a["recommendation_id"]] * R, 2)
            assert a["undo_info"]["est_monthly_saving"] == round(stored[a["recommendation_id"]] * R, 2)
    hist = sql("select total_cost, waste_cost, potential_saving, realised_saving from cost_history order by day")
    s = client.get("/api/summary").json()
    # KPIs that add up recommendations equal the sum of the rows as listed (each converted once)
    open_ = [v for (v,) in sql("select est_monthly_saving from recommendations where status='open' and action!='monitor'")]
    done = [v for (v,) in sql("select est_monthly_saving from recommendations where status='done'")]
    assert s["potential_saving"] == round(sum(round(v * R, 2) for v in open_), 2)
    assert s["executed_monthly_saving"] == round(sum(round(v * R, 2) for v in done), 2)
    listed = client.get("/api/recommendations", params={"status": "open", "include_monitor": "false"}).json()
    assert s["potential_saving"] == round(sum(r["est_monthly_saving"] for r in listed), 2)
    for c, db in zip(s["cost_history"], hist):
        assert [c["total_cost"], c["waste_cost"], c["potential_saving"], c["realised_saving"]] == \
            [round(v * R, 2) for v in db]


def test_money_guard_refuses_a_second_conversion():
    from api import money
    from cloudopt.money import DisplayMoney
    m = DisplayMoney("INR", 88.0)
    once = money.recommendation(m, {"est_monthly_saving": 10.0})
    assert once["est_monthly_saving"] == 880.0 and once["currency"] == "INR"
    with pytest.raises(RuntimeError):
        money.recommendation(m, once)


@needs_data
def test_currency_switch_to_usd_restores_dollars(client):
    """display.currency USD: the stored dollars come back unchanged, the rate is ignored."""
    from engine import service
    rt = service.get_runtime()
    inr = client.get("/api/summary").json()
    old = rt.cfg
    rt.cfg = old.model_copy(update={"display": old.display.model_copy(update={"currency": "USD"})})
    try:
        s = client.get("/api/summary").json()
        total, waste, _ = sql_costs()
        assert (s["currency"], s["symbol"]) == ("USD", "$")
        assert s["monthly_cost"] == pytest.approx(total, abs=0.01)
        assert s["monthly_cost"] == pytest.approx(inr["monthly_cost"] / old.display.usd_to_inr, abs=0.01)
        db_hist = sql("select total_cost from cost_history order by day")
        assert [c["total_cost"] for c in s["cost_history"]] == [round(t, 2) for (t,) in db_hist]
        rec = client.get("/api/recommendations").json()[0]
        assert rec["currency"] == "USD"
        assert rec["est_monthly_saving"] == round(sql("select est_monthly_saving from recommendations where id=:i",
                                                      i=rec["id"])[0][0], 2)
        m = client.get("/api/model").json()
        assert m["money"]["currency"] == "USD" and "bill_inr" in m["tables"]["D"][0]
    finally:
        rt.cfg = old
    assert client.get("/api/summary").json()["currency"] == "INR"
