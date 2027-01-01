"""AC-0.2: every tunable value the Guide names is in config.yaml with the right value."""
import datetime as dt

import pytest

from cloudopt.config import DEFAULT_CONFIG_PATH, load_config


@pytest.fixture(scope="module")
def cfg():
    return load_config(DEFAULT_CONFIG_PATH, env={})


def test_thresholds(cfg):
    t = cfg.thresholds
    assert t.idle_cpu_pct == 5.0
    assert t.idle_net_kbps == 5.0
    assert t.under_cpu_pct == 40.0
    assert t.under_mem_pct == 50.0
    assert t.under_min_cores == 2


def test_windows(cfg):
    w = cfg.windows
    assert (w.history_days, w.future_days) == (14, 7)
    assert (w.min_valid_history_days, w.min_valid_future_days) == (12, 6)
    assert w.min_samples_per_day == 200


def test_model_and_cost(cfg):
    assert cfg.model.tau == 0.8
    assert cfg.cost.price_per_vcpu_hour == 0.048
    assert cfg.cost.hours_per_month == 730


def test_split(cfg):
    s = cfg.split
    assert s.seed == 42
    assert s.test_fraction == 0.3
    assert s.train_cutoff == dt.date(2013, 8, 31)
    assert s.test_start == dt.date(2013, 9, 1)
    assert s.cost_weeks == [dt.date(2013, 9, d) for d in (1, 8, 15, 22)]


def test_aws_db_schedule(cfg):
    assert cfg.aws.region == "us-east-1"
    assert cfg.aws.adapter == "simulated"
    assert cfg.aws.endpoint_url is None                     # real AWS unless an emulator is named
    assert (cfg.aws.protected_tag.key, cfg.aws.protected_tag.value) == ("Environment", "production")
    assert cfg.db.url == "sqlite:///cloudopt.db"
    assert cfg.schedule.collect_interval_minutes == 60
    assert cfg.schedule.analyse_time == "00:30"


def test_data_source(cfg):
    assert cfg.data.repo_url.endswith("muse-research-lab/cloud-forecast-data-persistence")
    assert cfg.data.months == ["201307", "201308", "201309"]
    assert cfg.data.files_per_month == 500


def test_env_override():
    cfg = load_config(DEFAULT_CONFIG_PATH, env={
        "CLOUDOPT_MODEL__TAU": "0.9",
        "CLOUDOPT_DB__URL": "postgresql://u@h/cloudopt",
        "cloudopt_aws__adapter": "boto3",
        "CLOUDOPT_AWS__PROTECTED_TAG__VALUE": "prod",
        "OTHER_VAR": "ignored",
    })
    assert cfg.model.tau == 0.9
    assert cfg.db.url == "postgresql://u@h/cloudopt"
    assert cfg.aws.adapter == "boto3"
    assert cfg.aws.protected_tag.value == "prod"


def test_endpoint_url_env_override():
    cfg = load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_AWS__ADAPTER": "boto3",
                                                "CLOUDOPT_AWS__ENDPOINT_URL": "http://localhost:4566"})
    assert cfg.aws.adapter == "boto3" and cfg.aws.endpoint_url == "http://localhost:4566"


def test_env_override_validated():
    with pytest.raises(Exception):
        load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_AWS__ADAPTER": "azure"})
    with pytest.raises(Exception):
        load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_MODEL__UNKNOWN_KEY": "1"})


def test_paths_resolve_to_project_root(cfg):
    assert cfg.data_path == DEFAULT_CONFIG_PATH.parent / "data"
    assert cfg.results_path == DEFAULT_CONFIG_PATH.parent / "results"


def test_cli_adapter_and_endpoint_flags():
    from cloudopt.__main__ import apply_aws_overrides, build_parser
    env = {}
    apply_aws_overrides(build_parser().parse_args(["collect", "--endpoint-url", "http://localhost:4566"]), env)
    assert env == {"CLOUDOPT_AWS__ENDPOINT_URL": "http://localhost:4566", "CLOUDOPT_AWS__ADAPTER": "boto3"}
    env = {}
    apply_aws_overrides(build_parser().parse_args(["analyse", "--adapter", "simulated"]), env)
    assert env == {"CLOUDOPT_AWS__ADAPTER": "simulated"}
    env = {}
    apply_aws_overrides(build_parser().parse_args(["demo", "--no-serve"]), env)
    assert env == {}
    args = build_parser().parse_args(["localstack-seed", "--endpoint-url", "http://x:4566", "--reset"])
    assert args.endpoint_url == "http://x:4566" and args.reset


def test_demo_on_boto3_has_no_fast_forward():
    from cloudopt.__main__ import _run_demo_boto3
    cfg = load_config(DEFAULT_CONFIG_PATH, env={"CLOUDOPT_AWS__ADAPTER": "boto3"})
    with pytest.raises(SystemExit, match="simulated"):
        _run_demo_boto3(cfg, fast_forward=2, log=print, seed=False)
    with pytest.raises(SystemExit, match="endpoint"):
        _run_demo_boto3(cfg, fast_forward=0, log=print, seed=True)
