"""GET /api/model: the Part 1 study (Tables A-D, per-class metrics, feature importance,
model choice, thresholds, the honest-interpretation paragraph of ``summary.md``) as JSON,
with the three figures as URLs under ``/static/results/``.

Money: the study is computed in US dollars from the Guide's assumed $0.048 per vCPU-hour, and
``results/`` stays byte-identical. Tables D and D_by_week are served in USD as computed, each
money column with an ``<column>_inr`` twin at the configured rate; the ``interpretation`` items
show each quoted dollar amount in rupees followed by the dollars ('₹X / US$Y') (``interpretation_markdown``
is the text of summary.md as written); ``money`` gives the rate,
the display currency and the price in both currencies (decision F24)."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pandas as pd
from fastapi import APIRouter

from api import money
from api.deps import rt
from api.schemas import ModelOut

router = APIRouter(tags=["model"])

TABLES = {"A": "table_a_models.csv", "B": "table_b_seeds.csv", "C": "table_c_coverage.csv",
          "D": "table_d_cost.csv", "D_by_week": "table_d_cost_by_week.csv"}
FIGURES = {"fig1": "fig1_coverage_vs_accuracy.png", "fig2": "fig2_confusion.png",
           "fig3": "fig3_feature_importance.png"}
STATIC_PREFIX = "/static/results"


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    df = pd.read_csv(path, keep_default_na=True)
    out = []
    for rec in df.to_dict(orient="records"):
        out.append({k: (None if isinstance(x, float) and math.isnan(x) else
                        x.item() if hasattr(x, "item") else x) for k, x in rec.items()})
    return out


def read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def interpretation(summary_md: Path) -> tuple[list[str], str]:
    """The numbered points under '## How to read these results honestly'."""
    if not summary_md.exists():
        return [], ""
    text = summary_md.read_text(encoding="utf-8")
    m = re.search(r"^## How to read these results honestly\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return [], ""
    block = m.group(1).strip()
    items = [re.sub(r"^\d+\.\s*", "", p.strip()) for p in re.split(r"\n(?=\d+\.\s)", block) if p.strip()]
    return items, block


@router.get("/model", response_model=ModelOut)
def model():
    cfg = rt().cfg
    res = cfg.results_path
    m = money.current()
    items, block = interpretation(res / "summary.md")
    tables = {k: read_csv(res / f) for k, f in TABLES.items()}
    for k in ("D", "D_by_week"):
        tables[k] = money.study_table(m, tables[k])
    price = read_json(res / "models" / "thresholds.json").get("price_per_vcpu_hour", cfg.cost.price_per_vcpu_hour)
    return {
        "tables": tables,
        "money": money.study_money(m, price),
        "per_class": read_csv(res / "per_class_seed42.csv"),
        "feature_importance": read_csv(res / "feature_importance.csv")[:20],
        "model_choice": read_json(res / "model_choice.json"),
        "thresholds": read_json(res / "models" / "thresholds.json"),
        "data_summary": read_json(res / "data_summary.json"),
        "interpretation": [money.annotate_usd(t, m) for t in items],      # rupees first, USD kept
        "interpretation_markdown": block,
        "figures": {k: f"{STATIC_PREFIX}/{f}" for k, f in FIGURES.items() if (res / f).exists()},
    }
