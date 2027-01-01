"""The dashboard UI audit (Ram's 30-point checklist, spec AC-7.2, decision F23) passes, and fails on violations.

Runs dashboard/scripts/ui_audit.mjs with Node; skipped when Node is not installed.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DASH = ROOT / "dashboard"
SCRIPT = DASH / "scripts" / "ui_audit.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _run(script: Path) -> subprocess.CompletedProcess:
    return subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=120)


def test_ui_audit_passes_on_the_dashboard():
    out = _run(SCRIPT)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "UI audit passed" in out.stdout


def _copy_dashboard(tmp_path: Path) -> Path:
    dash = tmp_path / "dashboard"
    for name in ("src", "public", "scripts"):
        shutil.copytree(DASH / name, dash / name)
    for name in ("index.html", "package.json"):
        shutil.copy(DASH / name, dash / name)
    return dash


@pytest.mark.parametrize(
    "snippet, expected",
    [
        (".x { box-shadow: 0 2px 8px #0003; }", "box-shadow"),
        (".x { background: linear-gradient(#f4f1ea, #ebe6da); }", "gradient"),
        (".x { backdrop-filter: blur(6px); }", "backdrop-filter"),
        (".x { border-radius: 12px; }", "border-radius"),
        (".x { border-left: 3px solid var(--accent); }", "border-left"),
        (".x:hover { transform: translateY(-2px); }", "hover rule"),
        ("@keyframes glow { to { opacity: 0.5; } }", "@keyframes glow"),
        (".x { font-family: Inter, sans-serif; }", "banned font"),
        (".x { background: #ffffff; }", "pure white"),
        (".x { color: #7c3aed; }", "purple"),
        (".x::after { content: '—'; }", "em dash"),
    ],
)
def test_ui_audit_catches_css_violations(tmp_path, snippet, expected):
    dash = _copy_dashboard(tmp_path)
    with open(dash / "src" / "styles.css", "a", encoding="utf8") as f:
        f.write("\n" + snippet + "\n")
    out = _run(dash / "scripts" / "ui_audit.mjs")
    assert out.returncode == 1
    assert expected in out.stderr, out.stderr


@pytest.mark.parametrize(
    "code, expected",
    [
        ('import { Sparkles } from "lucide-react";\n', "icon library"),
        ('export const done = "Saved ✨";\n', "emoji"),
        ('export const ok = "✓ done";\n', "emoji"),
        ('export const arrow = "Review all →";\n', "arrow glyph"),
    ],
)
def test_ui_audit_catches_icon_and_glyph_violations(tmp_path, code, expected):
    dash = _copy_dashboard(tmp_path)
    (dash / "src" / "bad.jsx").write_text(code, encoding="utf8")
    out = _run(dash / "scripts" / "ui_audit.mjs")
    assert out.returncode == 1
    assert expected in out.stderr, out.stderr
