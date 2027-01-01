"""Figures 1-3 of Guide §8 (AC-3.3), matplotlib with the Agg backend (no display needed).

Colours follow the project's data-viz palette (light mode): series blue ``#2a78d6``,
orange ``#eb6834`` for the reference line, a single blue sequential ramp for the
confusion matrix, text in near-black / grey ink. PNGs are written with fixed
metadata so a re-run gives the same bytes.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
BLUES = LinearSegmentedColormap.from_list("seq_blue", ["#f3f7fd", "#9cc0ee", BLUE, "#0f3f7a"])
DPI = 150
_META = {"Software": None, "Creation Time": None}


def _style():
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": INK2, "axes.labelcolor": INK, "text.color": INK,
        "xtick.color": INK2, "ytick.color": INK2, "axes.titleweight": "bold",
        "axes.titlesize": 12, "axes.labelsize": 10, "font.size": 9,
        "axes.spines.top": False, "axes.spines.right": False, "svg.hashsalt": "cloudopt",
    })


def _save(fig, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=DPI, metadata=_META, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)
    return path


def coverage_figure(table, path, model_name: str, rule_accuracy: float | None = None, tau_mark=0.8):
    """Figure 1: accuracy on confident predictions vs coverage, one point per tau."""
    _style()
    fig, ax = plt.subplots(figsize=(6.4, 4.4))
    cov, acc = 100 * table["coverage"].to_numpy(), 100 * table["accuracy"].to_numpy()
    ax.plot(cov, acc, color=BLUE, lw=2, marker="o", ms=7, mec=SURFACE, mew=2, zorder=3,
            label=f"{model_name}, top probability ≥ τ")
    for c, a, t in zip(cov, acc, table["tau"]):
        bold = abs(t - tau_mark) < 1e-9
        ax.annotate(f"τ={t:g}\n{a:.1f}% @ {c:.0f}%" if bold else f"τ={t:g}", (c, a),
                    textcoords="offset points", xytext=(-70, -30) if bold else (8, 4), fontsize=8,
                    color=INK if bold else INK2, fontweight="bold" if bold else "normal",
                    arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8, shrinkB=5) if bold else None)
    if rule_accuracy is not None:
        ax.axhline(100 * rule_accuracy, color=ORANGE, lw=1.5, ls="--", zorder=2,
                   label=f"Threshold rule, all samples ({100 * rule_accuracy:.1f}%)")
    ax.set_xlabel("Coverage: share of test windows with a recommendation (%)")
    ax.set_ylabel("Accuracy on covered windows (%)")
    ax.set_title("Figure 1. Coverage vs accuracy (confidence gate τ)")
    ax.set_xlim(0, 105)
    lo = min(acc.min(), 100 * rule_accuracy if rule_accuracy else 100)
    ax.set_ylim(np.floor(lo / 5) * 5 - 2, 101)
    ax.grid(True, color=GRID, lw=0.8)
    ax.legend(loc="lower left", frameon=False)
    return _save(fig, path)


def confusion_figure(cm: np.ndarray, labels: list[str], path, model_name: str):
    """Figure 2: confusion matrix (counts, row-normalised shading)."""
    _style()
    cm = np.asarray(cm)
    share = cm / np.maximum(cm.sum(axis=1, keepdims=True), 1)
    fig, ax = plt.subplots(figsize=(5.4, 4.6))
    im = ax.imshow(share, cmap=BLUES, vmin=0, vmax=1)
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(j, i, f"{cm[i, j]:,}\n{100 * share[i, j]:.1f}%", ha="center", va="center",
                    fontsize=9, color="white" if share[i, j] > 0.55 else INK)
    ax.set_xticks(range(len(labels)), labels)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_xlabel("Predicted state")
    ax.set_ylabel("True state (next week)")
    ax.set_title(f"Figure 2. Confusion matrix, {model_name} (test)")
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cb.set_label("Share of true class (row %)")
    cb.outline.set_visible(False)
    return _save(fig, path)


def importance_figure(names: list[str], values: np.ndarray, path, model_name: str, top: int = 20,
                      kind: str = "impurity importance"):
    """Figure 3: top-``top`` features, horizontal bars, largest on top."""
    _style()
    order = np.argsort(-np.asarray(values), kind="stable")[:top][::-1]
    fig, ax = plt.subplots(figsize=(6.4, 0.28 * top + 1.2))
    v = np.asarray(values)[order]
    ax.barh(range(len(order)), v, color=BLUE, height=0.7)
    ax.set_yticks(range(len(order)), [names[i] for i in order])
    for k, val in enumerate(v):
        ax.text(val, k, f" {val:.3f}", va="center", fontsize=7.5, color=INK2)
    ax.set_xlabel(f"Mean decrease in impurity (normalised)" if "impurity" in kind else kind)
    ax.set_title(f"Figure 3. Top {top} features, {model_name}")
    ax.set_xlim(0, v.max() * 1.15)
    ax.grid(True, axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    return _save(fig, path)
