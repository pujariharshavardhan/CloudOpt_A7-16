"""Display money: USD to the display currency and Indian-style formatting (decision F24).

CloudOpt stores, computes and studies every amount in US dollars: AWS list prices are USD,
the database columns (``resources.hourly_price``, ``recommendations.est_monthly_saving``,
``cost_history.*``) are USD and the Part 1 study reproduces the Guide's USD figures. Amounts
are converted to the display currency only at the presentation boundary (the API in
``api/money.py``, the CLI and the report builder), exactly once, with the rate in
``config.yaml`` ``display.usd_to_inr``.

    from cloudopt.money import display_money, format_inr
    m = display_money()            # from config: currency INR at the configured rate
    m.amount(12.5)                 # 12.5 USD -> rupees, rounded to 2 decimals
    m.fmt(12.5)                    # "₹1,100.00" at 88.0
    format_inr(1234567.891)        # "₹12,34,567.89" (Indian digit grouping)

Indian grouping: the last three digits, then groups of two (12,34,56,789). Negative amounts
put the sign before the symbol (``-₹1,234.00``), as ``Intl.NumberFormat("en-IN")`` does in
the dashboard. Rounding is half away from zero on the decimal value, also as ``Intl``.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

SYMBOLS = {"INR": "₹", "USD": "$"}
RUPEE = SYMBOLS["INR"]


def _decimal(amount: float | int | Decimal, decimals: int) -> Decimal:
    d = amount if isinstance(amount, Decimal) else Decimal(repr(float(amount)))
    return d.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def group_indian(digits: str) -> str:
    """'1234567' -> '12,34,567' (last three digits, then pairs)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + pairs + [tail])


def group_western(digits: str) -> str:
    """'1234567' -> '1,234,567'."""
    return f"{int(digits):,}"


def _format(amount, decimals: int, symbol: str, grouping) -> str:
    q = _decimal(amount, decimals)
    sign = "-" if q < 0 else ""
    q = abs(q)
    text = f"{q:.{decimals}f}"
    whole, _, frac = text.partition(".")
    return f"{sign}{symbol}{grouping(whole)}" + (f".{frac}" if decimals > 0 else "")


def format_inr(amount: float | int | Decimal, decimals: int = 2) -> str:
    """Rupees with Indian digit grouping: 1234567.891 -> '₹12,34,567.89'."""
    return _format(amount, decimals, RUPEE, group_indian)


def format_usd(amount: float | int | Decimal, decimals: int = 2) -> str:
    """Dollars with Western grouping: 1234567.891 -> '$1,234,567.89'."""
    return _format(amount, decimals, SYMBOLS["USD"], group_western)


def format_money(amount, currency: str = "INR", decimals: int = 2) -> str:
    """An amount already in ``currency`` (no conversion here)."""
    return format_inr(amount, decimals) if currency == "INR" else format_usd(amount, decimals)


@dataclass(frozen=True)
class DisplayMoney:
    """Conversion from stored USD to the display currency."""
    currency: str            # "INR" or "USD"
    usd_to_inr: float        # the configured rate (used only when currency is INR)

    @property
    def symbol(self) -> str:
        return SYMBOLS[self.currency]

    @property
    def factor(self) -> float:
        """Display units per US dollar: the rate for INR, 1 for USD."""
        return float(self.usd_to_inr) if self.currency == "INR" else 1.0

    def convert(self, usd: Optional[float]) -> Optional[float]:
        """USD -> display currency, unrounded (None stays None)."""
        return None if usd is None else float(usd) * self.factor

    def amount(self, usd: Optional[float], ndigits: int = 2) -> Optional[float]:
        """USD -> display currency, rounded once to ``ndigits``."""
        return None if usd is None else round(float(usd) * self.factor, ndigits)

    def fmt(self, usd: Optional[float], decimals: int = 2) -> str:
        """USD -> formatted display amount ('₹1,100.00'); '-' for None."""
        return "-" if usd is None else format_money(float(usd) * self.factor, self.currency, decimals)

    def meta(self) -> dict:
        """The fields every API response that carries money includes."""
        return {"currency": self.currency, "symbol": self.symbol, "usd_to_inr": float(self.usd_to_inr)}


def display_money(cfg=None) -> DisplayMoney:
    """The configured display currency and rate (``config.yaml`` ``display``)."""
    if cfg is None:
        from cloudopt.config import get_config
        cfg = get_config()
    return DisplayMoney(currency=cfg.display.currency, usd_to_inr=cfg.display.usd_to_inr)
