"""T3.1: VM-level split (AC-3.1). Synthetic windows: 20 VMs x every day 2013-07-15 ... 2013-09-23."""
import json

import numpy as np
import pandas as pd

from ml.split import load_test_vms, split, split_vms, write_split_json


def synthetic_windows(n_vms=20):
    days = pd.date_range("2013-07-15", "2013-09-23", freq="D").strftime("%Y-%m-%d")
    return pd.DataFrame([(v, d) for v in range(1, n_vms + 1) for d in days], columns=["vm_id", "window_start"]).assign(y=0)


def test_split_vms_matches_definition():
    ids = list(range(1, 501))
    train, test = split_vms(ids, 42, 0.3)
    perm = np.random.default_rng(42).permutation(np.array(ids))
    assert test == sorted(perm[:150].tolist())
    assert len(train) == 350 and not set(train) & set(test)
    assert sorted(train + test) == ids


def test_split_disjoint_and_dates():
    s = split(synthetic_windows(), seed=42, test_frac=0.3)
    assert len(s.test_vms) == 6 and len(s.train_vms) == 14
    assert not set(s.train["vm_id"]) & set(s.test["vm_id"])
    assert set(s.test["vm_id"]) <= set(s.test_vms) and set(s.train["vm_id"]) <= set(s.train_vms)
    start_tr = pd.to_datetime(s.train["window_start"])
    assert (start_tr + pd.Timedelta(days=6)).max() == pd.Timestamp("2013-08-31")    # target ends by 31 Aug
    assert pd.to_datetime(s.test["window_start"]).min() == pd.Timestamp("2013-09-01")
    # windows whose target straddles the cut-off (t = 08-26 ... 08-31) are in neither set
    assert not s.train["window_start"].between("2013-08-26", "2013-08-31").any()


def test_split_deterministic_and_seed_dependent():
    w = synthetic_windows()
    a, b, c = split(w, seed=42), split(w, seed=42), split(w, seed=1)
    assert a.test_vms == b.test_vms and a.train.equals(b.train) and a.test.equals(b.test)
    assert a.test_vms != c.test_vms


def test_split_json_roundtrip(tmp_path):
    s = split(synthetic_windows(), seed=42)
    path = write_split_json(s, tmp_path)
    d = json.loads(path.read_text())
    assert d == {"seed": 42, "test_vms": s.test_vms, "train_vms": s.train_vms}
    assert load_test_vms(tmp_path, 42) == s.test_vms
