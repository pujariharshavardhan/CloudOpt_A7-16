"""``results/summary.md`` (AC-3.7): data counts, model choice, Tables A-D, the honest
interpretation in the order the Guide asks for (raw accuracy model vs rule ->
confident-only accuracy with coverage -> dangerous stops) and every §5 soft target
with the achieved value and met / not met.

"≈" targets are judged with the tolerance written next to each one (Guide §9.2:
"small differences are normal"); the tolerances are fixed here, not tuned to the result.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def _pct(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{100 * x:.1f} %"


def _n(v) -> str:
    return f"{v:,}" if isinstance(v, (int, np.integer)) else "n/a"


def _md_table(df: pd.DataFrame, floatfmt: str = "{:.4f}") -> str:
    def fmt(v):
        if isinstance(v, (bool, np.bool_)):
            return "yes" if v else ""
        if isinstance(v, (float, np.floating)):
            return "" if np.isnan(v) else floatfmt.format(v)
        return str(v)
    head = "| " + " | ".join(df.columns) + " |"
    sep = "|" + "|".join("---" for _ in df.columns) + "|"
    body = ["| " + " | ".join(fmt(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([head, sep, *body])


def _row(table: pd.DataFrame, col: str, key, value_col: str):
    r = table.loc[table[col] == key, value_col]
    return float(r.iloc[0]) if len(r) else float("nan")


def soft_targets(ta: pd.DataFrame, tc: pd.DataFrame, tb: pd.DataFrame, td: pd.DataFrame,
                 chosen: str, tau: float) -> pd.DataFrame:
    """One row per §5 soft target: target, tolerance used, achieved, met."""
    get = lambda m, c: _row(ta, "method", m, c)  # noqa: E731
    maj = get("Majority class", "test_accuracy")
    rule = get("Threshold rule (rule_label)", "test_accuracy")
    acc, f1, cv = get(chosen, "test_accuracy"), get(chosen, "test_macro_f1"), get(chosen, "cv_accuracy")
    a08, c08 = _row(tc, "tau", tau, "accuracy"), _row(tc, "tau", tau, "coverage")
    a95, c95 = _row(tc, "tau", 0.95, "accuracy"), _row(tc, "tau", 0.95, "coverage")
    mean = tb[tb["seed"] == "mean"].iloc[0]
    m_acc, r_acc = float(mean["model_accuracy"]), float(mean["rule_accuracy"])
    d = td.set_index("method")
    rule_d = int(d.loc["Threshold rule", "dangerous_stops"])
    all_d = int(d.loc[f"{chosen} (all)", "dangerous_stops"])
    tau_key = f"{chosen} (tau >= {tau:g})"
    tau_d = int(d.loc[tau_key, "dangerous_stops"])
    corr_pct = float(d.loc[tau_key, "correct_pct_of_oracle"])

    within = lambda x, lo, hi: bool(lo <= x <= hi)  # noqa: E731
    rows = [
        ("Majority-class test accuracy", "≈ 49 %", "47–51 %", _pct(maj), within(maj, .47, .51)),
        ("Threshold-rule test accuracy", "≈ 84 %", "82–86 %", _pct(rule), within(rule, .82, .86)),
        ("Chosen model is RF (by CV)", "RF", "exact", chosen, chosen == "Random Forest"),
        ("Chosen model test accuracy", "≈ 84 %", "82–86 %", _pct(acc), within(acc, .82, .86)),
        ("Chosen model test macro-F1", "≈ 0.80", "0.77–0.83", f"{f1:.3f}", within(f1, .77, .83)),
        ("Chosen model CV accuracy", "≈ 91 %", "89–93 %", _pct(cv), within(cv, .89, .93)),
        (f"Accuracy at τ = {tau:g}", "≈ 90–92 %", "89–93 %", _pct(a08), within(a08, .89, .93)),
        (f"Coverage at τ = {tau:g}", "≈ 60–65 %", "57–68 %", _pct(c08), within(c08, .57, .68)),
        ("Accuracy at τ = 0.95", "≈ 96 %", "94–98 %", _pct(a95), within(a95, .94, .98)),
        ("Coverage at τ = 0.95", "≈ 30 %", "25–35 %", _pct(c95), within(c95, .25, .35)),
        ("5-seed model mean accuracy", "≈ 83 %", "81–85 %", _pct(m_acc), within(m_acc, .81, .85)),
        ("5-seed mean: model within 1 pp of rule", "abs(model − rule) ≤ 1 pp", "exact",
         f"{100 * (m_acc - r_acc):+.1f} pp", abs(m_acc - r_acc) <= 0.01 + 1e-9),
        ("Dangerous stops, model (all) < rule", "model < rule", "exact", f"{all_d} vs {rule_d}", all_d < rule_d),
        (f"Dangerous stops, model at τ = {tau:g}", "≤ 5", "exact", str(tau_d), tau_d <= 5),
        (f"Correct savings at τ = {tau:g} (share of oracle waste)", "≈ 45 % with dangerous ≤ 5",
         "35–55 % and ≤ 5", f"{corr_pct:.1f} %, {tau_d} dangerous",
         within(corr_pct, 35, 55) and tau_d <= 5),
        ("Parity test (O5, AC-5.3)", "identical features, label, prediction", "AC",
         "checked by tests/test_parity.py in pytest (T5.2), not by this study", None),
    ]
    out = pd.DataFrame(rows, columns=["target", "Guide value", "tolerance used", "achieved", "met"])
    out["met"] = out["met"].map({True: "met", False: "not met", None: "pytest"})
    return out


def write_summary(path, *, data_summary: dict, split_sizes: dict, choice: dict, ta: pd.DataFrame,
                  per_class: pd.DataFrame, tb: pd.DataFrame, tc: pd.DataFrame, td: pd.DataFrame,
                  tau: float, top_features: list[str]) -> Path:
    chosen = choice["chosen_model"]
    st = soft_targets(ta, tc, tb, td, chosen, tau)
    get = lambda m, c: _row(ta, "method", m, c)  # noqa: E731
    rule_acc, acc = get("Threshold rule (rule_label)", "test_accuracy"), get(chosen, "test_accuracy")
    rule_f1, f1 = get("Threshold rule (rule_label)", "test_macro_f1"), get(chosen, "test_macro_f1")
    maj = get("Majority class", "test_accuracy")
    a08, c08 = _row(tc, "tau", tau, "accuracy"), _row(tc, "tau", tau, "coverage")
    a95, c95 = _row(tc, "tau", 0.95, "accuracy"), _row(tc, "tau", 0.95, "coverage")
    d = td.set_index("method")
    tau_key = f"{chosen} (tau >= {tau:g})"
    under = per_class[per_class["class"] == "Underutilized"].iloc[0]
    mean = tb[tb["seed"] == "mean"].iloc[0]
    std = tb[tb["seed"] == "std"].iloc[0] if (tb["seed"] == "std").any() else None
    n_met = int((st["met"] == "met").sum())
    n_judged = int((st["met"] != "pytest").sum())
    ds = data_summary
    cs = ds.get("class_share_pct", {})
    skipped = choice.get("skipped", {})

    lines = [
        "# CloudOpt Part 1 — study summary",
        "",
        "Generated by `python -m ml.run_all`. Every number below is read from the CSV/JSON files in this folder.",
        "",
        "## Data",
        "",
        f"- VM-days: {_n(ds.get('vm_days_before_drop'))} before / {_n(ds.get('vm_days_after_drop'))} "
        f"after dropping days with < {ds.get('min_samples_per_day', 200)} samples (Guide: 44,339 before) — AC-1.5.",
        f"- Windows: {_n(ds.get('n_windows'))} from {ds.get('n_vms_with_windows', 'n/a')} VMs; class share "
        f"Idle {cs.get('Idle', 'n/a')} % / Underutilized {cs.get('Underutilized', 'n/a')} % / Active "
        f"{cs.get('Active', 'n/a')} % (Guide: ≈ 32,000, 48.6 / 16.5 / 35.0 %) — AC-2.2.",
        f"- Split (seed {split_sizes['seed']}): {split_sizes['n_train_vms']} train VMs / {split_sizes['n_test_vms']} "
        f"test VMs; {split_sizes['n_train_windows']:,} train windows (target ends ≤ 2013-08-31) / "
        f"{split_sizes['n_test_windows']:,} test windows (start ≥ 2013-09-01) (Guide: 12,759 / 3,401) — AC-3.1.",
        "",
        "## Model choice",
        "",
        f"**{chosen}**, chosen by {choice['criterion']}. CV accuracy: "
        + ", ".join(f"{k} {100 * v:.2f} %" for k, v in choice["cv_accuracy"].items()) + ".",
    ]
    if skipped:
        lines.append("Not run: " + "; ".join(f"{k} — {v}" for k, v in skipped.items()) + ".")
    lines += [
        "",
        "## How to read these results honestly",
        "",
        f"1. **Raw accuracy.** On {split_sizes['n_test_windows']:,} September windows of "
        f"{split_sizes['n_test_vms']} VMs the model never saw, {chosen} reaches {_pct(acc)} accuracy "
        f"(macro-F1 {f1:.3f}) against {_pct(rule_acc)} (macro-F1 {rule_f1:.3f}) for the plain threshold "
        f"rule \"next week looks like last week\" and {_pct(maj)} for always answering the majority class. "
        f"The model is only {100 * (acc - rule_acc):+.1f} pp above the rule: most VMs keep their state from "
        f"one week to the next, so the rule is a strong baseline and `rule_label` is the model's "
        f"{'top' if top_features and top_features[0] == 'rule_label' else 'a leading'} feature. "
        f"CV accuracy ({_pct(get(chosen, 'cv_accuracy'))}) is higher than test accuracy for the rule too "
        f"({_pct(get('Threshold rule (rule_label)', 'cv_accuracy'))} in CV): the test windows are new VMs in a "
        f"later month, and that gap is the honest cost of predicting forward in time. Underutilized is the hardest class (recall {under['recall']:.3f}), sitting between "
        f"the other two.",
        f"2. **Confident predictions only.** Acting only when the top probability is ≥ τ = {tau:g}, accuracy "
        f"rises to {_pct(a08)} on {_pct(c08)} of the test windows; at τ = 0.95 it is {_pct(a95)} on {_pct(c95)}. "
        f"High accuracy is only meaningful together with this coverage: the remaining windows get \"monitor\", "
        f"not an action.",
        f"3. **Dangerous stops.** Over the four test weeks the rule would have marked "
        f"{int(d.loc['Threshold rule', 'dangerous_stops'])} truly Active VMs as Idle; the model "
        f"{int(d.loc[f'{chosen} (all)', 'dangerous_stops'])} when acting on everything and "
        f"{int(d.loc[tau_key, 'dangerous_stops'])} with the τ = {tau:g} gate, while still recovering "
        f"{float(d.loc[tau_key, 'correct_pct_of_oracle']):.1f} % of the oracle waste "
        f"(${float(d.loc[tau_key, 'correct_savings']):,.2f} of ${float(d.loc[tau_key, 'oracle_waste']):,.2f}).",
        f"4. **Stability.** Over seeds {', '.join(tb.loc[~tb['seed'].isin(['mean', 'std']), 'seed'])}: "
        f"{chosen} {_pct(float(mean['model_accuracy']))}"
        + (f" ± {100 * float(std['model_accuracy']):.1f} pp" if std is not None else "")
        + f", rule {_pct(float(mean['rule_accuracy']))}"
        + (f" ± {100 * float(std['rule_accuracy']):.1f} pp" if std is not None else "")
        + f". On raw accuracy the model and the rule are within the seed-to-seed spread of each other (mean difference "
        f"{100 * (float(mean['model_accuracy']) - float(mean['rule_accuracy'])):+.1f} pp); the model's value is "
        f"the calibrated confidence (point 2) and the fewer dangerous stops (point 3), which the rule cannot give.",
        "",
        f"## Soft targets (spec §5) — {n_met} of {n_judged} met",
        "",
        _md_table(st),
        "",
        "## Table A — model comparison (`table_a_models.csv`)",
        "",
        _md_table(ta),
        "",
        "## Per-class metrics, chosen model, seed 42 (`per_class_seed42.csv`)",
        "",
        _md_table(per_class),
        "",
        "## Table B — robustness over VM-split seeds (`table_b_seeds.csv`)",
        "",
        _md_table(tb),
        "",
        "## Table C — coverage vs accuracy (`table_c_coverage.csv`, Figure 1)",
        "",
        _md_table(tc),
        "",
        "## Table D — cost study, 4 test weeks from 2013-09-01 (`table_d_cost.csv`)",
        "",
        _md_table(td, "{:,.2f}"),
        "",
        "Weekly cost = cores × $0.048 × 168 h; waste fraction Idle 1.0 / Underutilized 0.5 / Active 0; "
        "dangerous = truly Active, predicted Idle. Per-week rows: `table_d_cost_by_week.csv`.",
        "",
        "## Figures",
        "",
        "- `fig1_coverage_vs_accuracy.png` — Figure 1, coverage vs accuracy",
        "- `fig2_confusion.png` — Figure 2, confusion matrix of the chosen model",
        "- `fig3_feature_importance.png` — Figure 3, top 20 features; top 5: " + ", ".join(top_features[:5]),
        "",
        "Saved model bundle: `models/model.joblib`, `models/feature_names.json`, `models/thresholds.json`.",
        "",
    ]
    path = Path(path)
    path.write_text("\n".join(lines))
    return path
