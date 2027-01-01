"""Small real slice of data/windows.csv for the Phase 3 tests (fast, no full training).

Every 12th VM id (42 VMs, about 2,700 windows: ~1,200 train / ~300 test after the split).
Tests using it are skipped when data/windows.csv has not been built.
"""
from functools import lru_cache

import pandas as pd
import pytest

from cloudopt.config import get_config


@lru_cache(maxsize=1)
def _slice() -> pd.DataFrame:
    path = get_config().data_path / "windows.csv"
    if not path.exists():
        return None
    w = pd.read_csv(path)
    ids = sorted(w["vm_id"].unique())[::12]
    return w[w["vm_id"].isin(ids)].reset_index(drop=True)


def windows_slice() -> pd.DataFrame:
    w = _slice()
    if w is None:
        pytest.skip("data/windows.csv not built (python -m ml.features)")
    return w.copy()
