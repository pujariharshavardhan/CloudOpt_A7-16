"""Decision F24: display currency. Formatter (Indian digit grouping), conversion once from
stored USD, the USD switch and the CLOUDOPT_DISPLAY__* overrides."""
import pytest

from cloudopt.config import DEFAULT_CONFIG_PATH, load_config
from cloudopt.money import (DisplayMoney, display_money, format_inr, format_money, format_usd, group_indian)


@pytest.mark.parametrize("amount, decimals, text", [
    (1234567.891, 2, "₹12,34,567.89"),
    (999.5, 2, "₹999.50"),
    (999.5, 0, "₹1,000"),
    (1e5, 2, "₹1,00,000.00"),
    (1e5, 0, "₹1,00,000"),
    (1e7, 2, "₹1,00,00,000.00"),
    (123456789012.5, 0, "₹1,23,45,67,89,013"),
    (-1234.0, 2, "-₹1,234.00"),
    (-1234567.891, 0, "-₹12,34,568"),
    (0, 2, "₹0.00"),
    (-0.004, 2, "₹0.00"),                     # rounds to zero: no "-0.00"
    (0.005, 2, "₹0.01"),                      # half away from zero, as Intl.NumberFormat
    (1000, 2, "₹1,000.00"),
    (12345.675, 2, "₹12,345.68"),
])
def test_format_inr_table(amount, decimals, text):
    assert format_inr(amount, decimals) == text


def test_group_indian():
    assert [group_indian(s) for s in ("1", "12", "123", "1234", "12345", "123456", "1234567", "12345678")] == \
        ["1", "12", "123", "1,234", "12,345", "1,23,456", "12,34,567", "1,23,45,678"]


def test_format_usd_and_money():
    assert format_usd(1234567.891) == "$1,234,567.89"
    assert format_usd(-5) == "-$5.00"
    assert format_money(1e5, "INR", 0) == "₹1,00,000"
    assert format_money(1e5, "USD", 0) == "$100,000"


def test_config_default_is_inr_at_placeholder_rate():
    cfg = load_config(DEFAULT_CONFIG_PATH, env={})
    assert cfg.display.currency == "INR"
    assert cfg.display.usd_to_inr == 88.0                       # approximate placeholder (2026-11-19)
    assert cfg.cost.price_per_vcpu_hour == 0.048                # the study's price stays in USD
    m = display_money(cfg)
    assert m.meta() == {"currency": "INR", "symbol": "₹", "usd_to_inr": 88.0}


def test_config_override_rate_and_currency():
    cfg = load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_DISPLAY__USD_TO_INR": "83.25"})
    assert cfg.display.usd_to_inr == 83.25 and cfg.display.currency == "INR"
    assert display_money(cfg).amount(10) == 832.5
    cfg = load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_DISPLAY__CURRENCY": "usd"})
    assert cfg.display.currency == "USD"


@pytest.mark.parametrize("bad", [{"CLOUDOPT_DISPLAY__CURRENCY": "EUR"}, {"CLOUDOPT_DISPLAY__USD_TO_INR": "0"},
                                 {"CLOUDOPT_DISPLAY__USD_TO_INR": "-1"}])
def test_config_rejects_bad_display(bad):
    with pytest.raises(Exception):
        load_config(DEFAULT_CONFIG_PATH, env=bad)


def test_usd_switch_ignores_the_rate():
    m = DisplayMoney("USD", 88.0)
    assert m.factor == 1.0 and m.symbol == "$"
    assert m.amount(12.345) == 12.35 and m.fmt(1787.344) == "$1,787.34"
    assert m.meta()["currency"] == "USD"


def test_conversion_is_one_multiplication_rounded_once():
    m = DisplayMoney("INR", 88.0)
    assert m.convert(None) is None and m.amount(None) is None and m.fmt(None) == "-"
    usd = 1787.343561
    assert m.convert(usd) == usd * 88.0
    assert m.amount(usd) == round(usd * 88.0, 2)
    assert m.fmt(usd) == format_inr(usd * 88.0)
    assert m.fmt(0.048, 2) == "₹4.22"                      # the study's vCPU-hour price in rupees


def test_report_check_traces_rupee_amounts_only_through_the_rate(tmp_path):
    """report/check_numbers.py: a ₹ amount passes as a source value x rate, never on its own digits."""
    import sys
    from decimal import Decimal
    from cloudopt.config import PROJECT_ROOT
    sys.path.insert(0, str(PROJECT_ROOT / "report"))
    import check_numbers as cn
    res = tmp_path / "results"
    res.mkdir()
    (res / "t.csv").write_text("bill,n\n14281.34,592\n")
    src = tmp_path / "sources.txt"
    src.write_text("")
    md = tmp_path / "r.md"
    md.write_text("Bill ₹12,56,757.92 for 592 VM-weeks at ₹88 per dollar, or $14,281.34.\n")
    assert cn.check(md, res, src, rate=Decimal("88.0")) == []
    md.write_text("Bill ₹14,281.34.\n")                    # USD digits behind a rupee sign: refused
    assert [t for _, t, _ in cn.check(md, res, src, rate=Decimal("88.0"))] == ["₹14,281.34"]
    md.write_text("Bill ₹12,56,757.93.\n")                 # off by a paisa: refused
    assert len(cn.check(md, res, src, rate=Decimal("88.0"))) == 1
