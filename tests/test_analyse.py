"""T5.2: daily analysis (AC-5.2) and the model-bundle check (AC-2.3)."""
import collections
import json
import shutil

import pytest
from sqlalchemy import delete, func, select, update

from collector.collect import run as collect
from conftest import DAY, needs_data
from db.models import DailyFeature, Metric, Prediction, Resource
from engine.analyse import run as analyse
from engine.model import load_bundle

pytestmark = needs_data


@pytest.fixture
def collected(session, sim):
    collect(sim, session)
    session.commit()
    return sim


def test_one_prediction_per_resource_per_run_date(session, bundle, collected):
    res = analyse(session, bundle, collected.today())
    session.commit()
    preds = session.scalars(select(Prediction)).all()
    assert len(preds) == len(res.rows) == 13 + 2 + 1             # instances + unattached volumes + EIP
    analyse(session, bundle, collected.today())                  # same day again -> updated, not duplicated
    session.commit()
    assert session.scalar(select(func.count()).select_from(Prediction)) == 16
    states = collections.Counter(p.predicted_state.value for p in preds)
    assert sum(states.values()) == 16 and "collecting" not in states
    ec2 = [p for p in preds if p.resource_id.startswith("i-")]
    assert all(0 <= p.confidence <= 1 and p.n_valid_days == 14 for p in ec2)
    assert all(abs(sum(p.probabilities.values()) - 1) < 1e-9 for p in ec2)
    assert all(p.current_state is not None and p.model_version.startswith("Random Forest") for p in ec2)
    # daily_features holds the raw daily_rows of the 14 history days
    assert session.scalar(select(func.count()).select_from(DailyFeature)) == 13 * 14
    f = session.scalar(select(DailyFeature).where(DailyFeature.resource_id == "i-sim-102")
                       .order_by(DailyFeature.day.desc()))
    assert f.day == collected.today() - DAY and f.n_samples >= 200 and f.cores == 4


def test_next_day_gets_its_own_row(session, bundle, collected):
    analyse(session, bundle, collected.today())
    collected.advance(1)
    collect(collected, session)
    analyse(session, bundle, collected.today())
    session.commit()
    per = collections.Counter(p.resource_id for p in session.scalars(select(Prediction)))
    assert set(per.values()) == {2}


def test_fewer_than_12_valid_days_is_collecting(session, bundle, collected):
    cutoff = collected.now() - 10 * DAY
    session.execute(delete(Metric).where(Metric.resource_id == "i-sim-3", Metric.timestamp < cutoff))
    res = analyse(session, bundle, collected.today())
    r = res.by_id("i-sim-3")
    assert r.predicted_state == "collecting" and r.confidence is None and r.n_valid_days == 10
    assert r.current_state in {"idle", "underutilized", "active"}    # rule label of the last 7 days
    p = session.scalar(select(Prediction).where(Prediction.resource_id == "i-sim-3"))
    assert p.predicted_state.value == "collecting" and p.n_valid_days == 10


def test_no_metrics_at_all_is_collecting(session, bundle, collected):
    session.execute(delete(Metric).where(Metric.resource_id == "i-sim-3"))
    r = analyse(session, bundle, collected.today()).by_id("i-sim-3")
    assert r.predicted_state == "collecting" and r.n_valid_days == 0 and r.current_state is None


def test_volumes_and_eip_idle_without_model(session, bundle, collected):
    res = analyse(session, bundle, collected.today())
    for rid in ["vol-sim-0001", "vol-sim-0002", "eipalloc-sim-0001"]:
        r = res.by_id(rid)
        assert (r.current_state, r.predicted_state, r.confidence) == ("idle", "idle", 1.0)
        assert r.features is None
    assert all(r.resource_id != "db-sim-orders" for r in res.rows)       # RDS is inventory only


def test_stopped_instance_not_analysed(session, bundle, collected):
    session.execute(update(Resource).where(Resource.id == "i-sim-21").values(state="stopped"))
    res = analyse(session, bundle, collected.today())
    assert all(r.resource_id != "i-sim-21" for r in res.rows)


def test_missing_memory_is_imputed(session, bundle, collected):
    session.execute(update(Metric).where(Metric.resource_id == "i-sim-102").values(mem_pct=None))
    r = analyse(session, bundle, collected.today()).by_id("i-sim-102")
    assert r.features["mem_mean_mean"] != r.features["mem_mean_mean"]      # NaN reaches the model
    assert r.predicted_state in {"idle", "underutilized", "active"} and 0 < r.confidence <= 1


def test_tampered_feature_names_refused(tmp_path):
    from cloudopt.config import get_config
    src = get_config().results_path / "models"
    dst = tmp_path / "models"
    shutil.copytree(src, dst)
    assert load_bundle(dst).feature_names == json.loads((src / "feature_names.json").read_text())
    names = json.loads((dst / "feature_names.json").read_text())
    names[0], names[1] = names[1], names[0]
    (dst / "feature_names.json").write_text(json.dumps(names))
    with pytest.raises(ValueError, match="FEATURE_NAMES"):
        load_bundle(dst)
