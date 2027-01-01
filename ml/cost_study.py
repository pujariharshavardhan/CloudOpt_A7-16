"""Cost study (AC-3.5, Step 8, algorithm A5) -> ``results/table_d_cost.csv``.

Four non-overlapping test weeks starting on the configured ``cost_weeks``
(2013-09-01, -08, -15, -22). For each week, one window per test VM: the window
whose ``window_start`` equals the week start (VMs without it are skipped).

* weekly cost of a VM  = cores x price_per_vcpu_hour (0.048) x 168 h
* waste fraction       = Idle 1.0, Underutilized 0.5, Active 0.0 (by predicted class)
* bill                 = sum of weekly cost; oracle waste = sum cost x waste(truth)

Methods: the threshold rule (``rule_label``), the model on every window
("model (all)"), and the model only where its top probability >= tau
("model (tau >= 0.8)"; below tau no saving is claimed and no recommendation made).

* recommendations = windows where the method acts: pred != Active (and conf >= tau)
* claimed savings = sum cost x waste(pred) over those windows
* correct savings = the same sum restricted to pred == truth
* dangerous stops = truth Active and pred Idle (among the windows acted on)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cloudopt.config import get_config
from engine.rules import ACTIVE, IDLE, UNDERUTILIZED

WASTE = {IDLE: 1.0, UNDERUTILIZED: 0.5, ACTIVE: 0.0}
HOURS_PER_WEEK = 168


def waste_fraction(classes) -> np.ndarray:
    c = np.asarray(classes, dtype=int)
    return np.select([c == IDLE, c == UNDERUTILIZED], [WASTE[IDLE], WASTE[UNDERUTILIZED]], 0.0)


def week_windows(test: pd.DataFrame, weeks) -> pd.DataFrame:
    """The windows starting exactly on each cost week (one per VM per week)."""
    weeks = [pd.Timestamp(w).strftime("%Y-%m-%d") for w in weeks]
    w = test[test["window_start"].astype(str).isin(weeks)]
    return w.drop_duplicates(["vm_id", "window_start"])


def method_row(name: str, cost, truth, pred, acts) -> dict:
    """Totals for one method. ``acts`` = mask of windows where the method makes a recommendation."""
    cost, truth, pred = np.asarray(cost, float), np.asarray(truth, int), np.asarray(pred, int)
    acts = np.asarray(acts, bool) & (pred != ACTIVE)
    saving = cost * waste_fraction(pred) * acts
    return {
        "method": name,
        "recommendations": int(acts.sum()),
        "claimed_savings": float(saving.sum()),
        "correct_savings": float(saving[pred == truth].sum()),
        "dangerous_stops": int((acts & (truth == ACTIVE) & (pred == IDLE)).sum()),
    }


def cost_table(frame: pd.DataFrame, model_pred, model_conf, tau: float | None = None,
               price: float | None = None, model_name: str = "model") -> pd.DataFrame:
    """Table D on ``frame`` (columns ``cores``, ``y``, ``rule_label``), aligned with the model outputs."""
    cfg = get_config()
    tau = cfg.model.tau if tau is None else tau
    price = cfg.cost.price_per_vcpu_hour if price is None else price
    cost = frame["cores"].to_numpy(float) * price * HOURS_PER_WEEK
    truth = frame["y"].to_numpy(int)
    rule = frame["rule_label"].fillna(ACTIVE).to_numpy(int)
    pred, conf = np.asarray(model_pred, int), np.asarray(model_conf, float)
    everyone = np.ones(len(frame), bool)
    rows = [method_row("Threshold rule", cost, truth, rule, everyone),
            method_row(f"{model_name} (all)", cost, truth, pred, everyone),
            method_row(f"{model_name} (tau >= {tau:g})", cost, truth, pred, conf >= tau)]
    bill, oracle = float(cost.sum()), float((cost * waste_fraction(truth)).sum())
    df = pd.DataFrame(rows)
    df.insert(1, "n_windows", len(frame))
    df.insert(2, "bill", bill)
    df.insert(3, "oracle_waste", oracle)
    df["correct_pct_of_oracle"] = 100 * df["correct_savings"] / oracle if oracle else np.nan
    df["claimed_pct_of_bill"] = 100 * df["claimed_savings"] / bill if bill else np.nan
    for c in ("bill", "oracle_waste", "claimed_savings", "correct_savings"):
        df[c] = df[c].round(2)
    for c in ("correct_pct_of_oracle", "claimed_pct_of_bill"):
        df[c] = df[c].round(2)
    return df


def cost_study(test: pd.DataFrame, proba, weeks=None, tau: float | None = None,
               price: float | None = None, model_name: str = "model") -> tuple[pd.DataFrame, pd.DataFrame]:
    """(totals over the 4 weeks, per-week breakdown). ``proba`` aligned with ``test`` rows."""
    weeks = get_config().split.cost_weeks if weeks is None else weeks
    proba = np.asarray(proba, float)
    test = test.reset_index(drop=True)
    sel = week_windows(test, weeks)
    pred, conf = proba[sel.index].argmax(axis=1), proba[sel.index].max(axis=1)
    totals = cost_table(sel, pred, conf, tau, price, model_name)
    per_week = []
    starts = sel["window_start"].astype(str).to_numpy()
    for w in weeks:
        ws = pd.Timestamp(w).strftime("%Y-%m-%d")
        m = starts == ws
        t = cost_table(sel[m], pred[m], conf[m], tau, price, model_name)
        t.insert(0, "week_start", ws)
        per_week.append(t)
    return totals, pd.concat(per_week, ignore_index=True)
