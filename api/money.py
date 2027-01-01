"""The API's one money boundary (decision F24): stored USD -> display currency.

The database, the engine and the study keep every amount in US dollars. Every route that
returns money passes its rows through one function of this module, which multiplies by the
configured rate once (``config.yaml`` ``display``; ``cloudopt.money.DisplayMoney``), rounds
once and stamps the row with ``currency``, ``symbol`` and ``usd_to_inr``. A row that already
carries ``currency`` is refused, so nothing can be converted twice.

Field names stay as they were (``monthly_cost``, ``est_monthly_saving``, ...); their unit is
the display currency named by ``currency``. ``/api/model`` is the exception: the study's
Table D is served in USD as computed, with an ``<column>_inr`` twin of each money column.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from cloudopt.money import DisplayMoney, display_money

SUMMARY_KEYS = ("monthly_cost", "waste_cost", "potential_saving", "realised_saving", "executed_monthly_saving")
HISTORY_KEYS = ("total_cost", "waste_cost", "potential_saving", "realised_saving")
TABLE_D_MONEY = ("bill", "oracle_waste", "claimed_savings", "correct_savings")
CENTS, PRICE_DIGITS = 2, 6           # amounts to 2 decimals; hourly prices keep 6 so x 730 stays exact to the paisa


def current() -> DisplayMoney:
    from api.deps import rt
    return display_money(rt().cfg)


def _once(d: dict) -> dict:
    if "currency" in d:
        raise RuntimeError("money row converted twice (it already carries 'currency')")
    return dict(d)


def _amt(m: DisplayMoney, usd: Optional[float], nd: int = CENTS) -> Optional[float]:
    return m.amount(usd, nd)


def line_total(m: DisplayMoney, usd_lines: list[Optional[float]]) -> float:
    """Sum of amounts as each line is shown (converted once, rounded to the paisa), so a total
    equals the sum of the rows the dashboard lists under it."""
    return round(sum(_amt(m, x or 0.0) for x in usd_lines), CENTS)


def summary(m: DisplayMoney, out: dict[str, Any], lines: Optional[dict[str, list]] = None) -> dict[str, Any]:
    """``/api/summary``: the KPI amounts and the daily cost series. ``lines`` maps a KPI to the
    stored USD amounts it adds up (recommendation savings): that KPI is their ``line_total``."""
    d = _once(out)
    lines = lines or {}
    for k in SUMMARY_KEYS:
        d[k] = line_total(m, lines[k]) if k in lines else _amt(m, d[k])
    d["cost_history"] = [{**c, **{k: _amt(m, c[k]) for k in HISTORY_KEYS}} for c in d["cost_history"]]
    return {**d, **m.meta()}


def recommendation(m: DisplayMoney, rec: dict[str, Any]) -> dict[str, Any]:
    """A recommendation row (list, approve / reject / execute, resource detail, brief)."""
    d = _once(rec)
    d["est_monthly_saving"] = _amt(m, d.get("est_monthly_saving"))
    return {**d, **m.meta()}


def resource(m: DisplayMoney, row: dict[str, Any]) -> dict[str, Any]:
    """A resource row: monthly cost, waste, hourly price and its recommendation brief."""
    d = _once(row)
    d["monthly_cost"] = _amt(m, d["monthly_cost"])
    d["waste_cost"] = _amt(m, d["waste_cost"])
    d["hourly_price"] = _amt(m, d.get("hourly_price"), PRICE_DIGITS)
    if d.get("recommendation") is not None:
        d["recommendation"] = recommendation(m, d["recommendation"])
    return {**d, **m.meta()}


def action(m: DisplayMoney, log: dict[str, Any]) -> dict[str, Any]:
    """An action-log row: the saving it quotes and the price it kept for undo."""
    d = _once(log)
    if "est_monthly_saving" in d:
        d["est_monthly_saving"] = _amt(m, d["est_monthly_saving"])
    if isinstance(d.get("previous_state"), dict) and "hourly_price" in d["previous_state"]:
        d["previous_state"] = {**d["previous_state"],
                               "hourly_price": _amt(m, d["previous_state"]["hourly_price"], PRICE_DIGITS)}
    if isinstance(d.get("undo_info"), dict) and "est_monthly_saving" in d["undo_info"]:
        d["undo_info"] = {**d["undo_info"], "est_monthly_saving": _amt(m, d["undo_info"]["est_monthly_saving"])}
    return {**d, **m.meta()}


def job_result(m: DisplayMoney, result: dict[str, Any]) -> dict[str, Any]:
    """``/api/jobs/*`` result: the day's cost row and the open recommendations' saving."""
    d = _once(result)
    if isinstance(d.get("cost"), dict):
        d["cost"] = {k: (_amt(m, v) if k in HISTORY_KEYS else v) for k, v in d["cost"].items()}
    if isinstance(d.get("recommendations"), dict) and "potential_saving" in d["recommendations"]:
        d["recommendations"] = {**d["recommendations"],
                                "potential_saving": _amt(m, d["recommendations"]["potential_saving"])}
    return {**d, **m.meta()}


def study_table(m: DisplayMoney, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Table D (and by week): the USD columns as computed, plus ``<col>_inr`` at the configured
    rate (whatever the display currency is)."""
    out = []
    for r in rows:
        d = dict(r)
        for k in TABLE_D_MONEY:
            if k in d:
                d[f"{k}_inr"] = None if d[k] is None else round(float(d[k]) * float(m.usd_to_inr), CENTS)
        out.append(d)
    return out


USD_IN_TEXT = re.compile(r"\$(\d[\d,]*(?:\.\d+)?)")


def annotate_usd(text: str, m: DisplayMoney) -> str:
    """Study prose quotes US dollars ('$2,927.23'). With the INR display each amount is shown in
    rupees first with the original kept: '₹2,57,596.24 / US$2,927.23'. USD display: unchanged."""
    if m.currency != "INR" or not text:
        return text
    return USD_IN_TEXT.sub(lambda g: f"{m.fmt(float(g.group(1).replace(',', '')))} / US${g.group(1)}", text)


def study_money(m: DisplayMoney, price_per_vcpu_hour: float) -> dict[str, Any]:
    """The ``money`` block of ``/api/model``: the study is in USD; the rate shows its rupee twin."""
    return {**m.meta(), "study_currency": "USD", "price_per_vcpu_hour_usd": price_per_vcpu_hour,
            "price_per_vcpu_hour_inr": round(price_per_vcpu_hour * float(m.usd_to_inr), 4)}
