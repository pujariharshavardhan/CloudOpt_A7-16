"""T3.5: cost study (AC-3.5).

Hand example, one week, price 0.048, 168 h -> cost per core 8.064:
  VM  cores cost    truth  rule  model (conf)
  A   2     16.128  Idle   Idle  Idle  (0.90)
  B   4     32.256  Under  Under Under (0.85)
  C   8     64.512  Active Active Active (0.95)
  D   1      8.064  Active Idle  Idle  (0.70)   <- mispredicted Active -> Idle
bill 120.96; oracle waste = 16.128 + 0.5 * 32.256 = 32.256
rule / model (all): recs 3, claimed 16.128 + 16.128 + 8.064 = 40.32, correct 32.256, dangerous 1
model (tau >= 0.8): D below tau -> recs 2, claimed = correct = 32.256, dangerous 0
"""
import numpy as np
import pandas as pd
import pytest

from ml.cost_study import cost_study, cost_table, waste_fraction


def hand_frame():
    return pd.DataFrame({"vm_id": [1, 2, 3, 4], "window_start": "2013-09-01", "cores": [2, 4, 8, 1],
                         "y": [0, 1, 2, 2], "rule_label": [0.0, 1.0, 2.0, 0.0]})


PROBA = np.array([[0.90, 0.05, 0.05], [0.10, 0.85, 0.05], [0.0, 0.05, 0.95], [0.70, 0.10, 0.20]])


def test_waste_fraction():
    assert waste_fraction([0, 1, 2]).tolist() == [1.0, 0.5, 0.0]


def test_hand_example():
    t = cost_table(hand_frame(), PROBA.argmax(1), PROBA.max(1), tau=0.8, price=0.048, model_name="RF").set_index("method")
    assert t["bill"].unique().tolist() == [120.96] and t["oracle_waste"].unique().tolist() == [32.26]
    for m in ("Threshold rule", "RF (all)"):
        assert (t.loc[m, "recommendations"], t.loc[m, "dangerous_stops"]) == (3, 1)
        assert t.loc[m, "claimed_savings"] == pytest.approx(40.32)
        assert t.loc[m, "correct_savings"] == pytest.approx(32.26)
    g = t.loc["RF (tau >= 0.8)"]
    assert (g["recommendations"], g["dangerous_stops"]) == (2, 0)
    assert g["claimed_savings"] == g["correct_savings"] == pytest.approx(32.26)
    assert g["correct_pct_of_oracle"] == 100.0


def test_week_selection_and_invariants():
    rng = np.random.default_rng(0)
    frames = []
    for d in pd.date_range("2013-08-30", "2013-09-25", freq="D").strftime("%Y-%m-%d"):
        f = pd.DataFrame({"vm_id": range(10), "window_start": d, "cores": rng.integers(1, 9, 10),
                          "y": rng.integers(0, 3, 10)})
        frames.append(f.assign(rule_label=rng.integers(0, 3, 10).astype(float)))
    test = pd.concat(frames, ignore_index=True)
    proba = rng.dirichlet([1, 1, 1], len(test))
    totals, by_week = cost_study(test, proba, tau=0.8, price=0.048, model_name="RF")
    assert totals["n_windows"].iloc[0] == 40                     # 4 weeks x 10 VMs, only the week-start windows
    assert sorted(by_week["week_start"].unique()) == ["2013-09-01", "2013-09-08", "2013-09-15", "2013-09-22"]
    assert (totals["claimed_savings"] >= totals["correct_savings"]).all()
    t = totals.set_index("method")
    assert t.loc["RF (tau >= 0.8)", "recommendations"] <= t.loc["RF (all)", "recommendations"]
    assert by_week.groupby("method")["bill"].sum().round(2).unique() == pytest.approx(totals["bill"].iloc[0])
