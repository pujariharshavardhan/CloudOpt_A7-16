"""AC-1.1: download() skips when the three month folders are complete, else sparse-checks out."""
import subprocess
from pathlib import Path

import pytest

from cloudopt.config import get_config
from ml import data


def _fake_repo_run(calls):
    def run(cmd, check=True, **kw):
        calls.append(cmd)
        if "checkout" in cmd and "sparse-checkout" not in cmd:
            repo = Path(cmd[cmd.index("-C") + 1])
            for m in get_config().data.months:
                (repo / "bitbrains" / m).mkdir(parents=True)
                for i in range(1, 501):
                    (repo / "bitbrains" / m / f"{i}.csv").write_text("x\n")
            (repo / "LICENSE").write_text("MIT License\n")
        elif "clone" in cmd:
            Path(cmd[-1]).mkdir(parents=True)
        return subprocess.CompletedProcess(cmd, 0)
    return run


def test_download_sparse_then_skip(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(data.subprocess, "run", _fake_repo_run(calls))
    dest = data.download(tmp_path / "bitbrains")
    for m in ("201307", "201308", "201309"):
        assert len(list((dest / m).glob("*.csv"))) == 500
    assert (dest / "LICENSE").exists()
    sparse = next(c for c in calls if "sparse-checkout" in c)
    assert sparse[-3:] == ["bitbrains/201307", "bitbrains/201308", "bitbrains/201309"]
    assert not any("1201308" in " ".join(c) for c in calls)

    calls.clear()
    data.download(tmp_path / "bitbrains")       # second call: no git at all
    assert calls == []


def test_real_data_present_is_skipped(monkeypatch):
    dest = data.bitbrains_dir()
    if not all(data._month_complete(dest / m, 500) for m in ("201307", "201308", "201309")):
        pytest.skip("Bitbrains data not downloaded on this machine")
    monkeypatch.setattr(data.subprocess, "run", lambda *a, **k: pytest.fail("must not call git"))
    assert data.download() == dest
