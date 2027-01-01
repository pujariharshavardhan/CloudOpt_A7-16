"""CloudOpt command line (AC-0.5).

    python -m cloudopt init [--drop]           create the schema (and forget a saved simulated account)
    python -m cloudopt collect                 one collection pass (inventory + new metrics)
    python -m cloudopt analyse                 analysis + recommendations + cost for today
    python -m cloudopt demo [--fast-forward N] [--start YYYY-MM-DD] [--no-serve] [--host H] [--port P]
                                               fresh DB -> collect -> daily job -> N x (advance one
                                               simulated day, collect, daily job) -> serve the API
    python -m cloudopt serve [--host H] [--port P]   start the API (api.main:app) with uvicorn
    python -m cloudopt scheduler               run the hourly / daily jobs (blocking)
    python -m cloudopt localstack-seed [--endpoint-url URL] [--reset]
                                               seed LocalStack / moto server with a demo account
                                               (docs/LOCALSTACK.md); never runs against real AWS

Every platform command also takes ``--adapter simulated|boto3`` and ``--endpoint-url URL``
(an AWS-compatible endpoint such as LocalStack; implies ``--adapter boto3``). They set
``CLOUDOPT_AWS__ADAPTER`` / ``CLOUDOPT_AWS__ENDPOINT_URL`` for this process, e.g.

    python -m cloudopt demo --endpoint-url http://localhost:4566 --seed

Money is printed in the display currency (``config.yaml`` ``display``: rupees by default, at
the configured USD to INR rate; ``CLOUDOPT_DISPLAY__CURRENCY=USD`` prints dollars). The
database and the engine keep US dollars; the stored values are listed as ``cost_usd``.

The database is ``config.db.url`` (``CLOUDOPT_DB__URL`` overrides it); the simulated
account is persisted next to a SQLite file DB (``<name>.sim.json``), so ``serve`` and
``scheduler`` continue what ``demo`` or ``collect`` started.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import sys

from cloudopt.config import get_config
from cloudopt.money import display_money

MONEY_KEYS = ("total_cost", "waste_cost", "potential_saving", "realised_saving")


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=False))


def display_cost(row: dict, m=None) -> dict:
    """A cost row in stored USD -> the same row with each amount formatted in the display
    currency ('₹1,57,285.74'), plus ``currency`` and ``usd_to_inr``."""
    m = m or display_money()
    out = {k: (m.fmt(v) if k in MONEY_KEYS else v) for k, v in row.items()}
    return {**out, "currency": m.currency, "usd_to_inr": m.usd_to_inr}


def money_line(cost: dict, m=None) -> str:
    """'cost ₹1,57,285.74/month, waste ₹76,703.44' for the demo log."""
    m = m or display_money()
    return f"cost {m.fmt(cost['total_cost'])}/month, waste {m.fmt(cost['waste_cost'])}"


def _ensure_schema() -> None:
    from db.init import init_db
    init_db(get_config().db.url)


def cmd_init(args) -> None:
    from db.init import init_db
    from engine.service import reset_runtime, sim_state_path
    cfg = get_config()
    init_db(cfg.db.url, drop=args.drop)
    p = sim_state_path(cfg)
    if p is not None and p.exists():
        p.unlink()
    reset_runtime()
    print(f"schema ready at {cfg.db.url}" + (" (dropped first)" if args.drop else ""))


def cmd_collect(args) -> None:
    from engine import service
    _ensure_schema()
    out = service.run_collect()
    out.pop("new_metrics_per_resource", None)
    _print(out)


def _short_daily(out: dict) -> dict:
    return {"run_date": out["run_date"], "predicted_state_counts": out["predicted_state_counts"],
            "recommendations": {k: out["recommendations"][k] for k in ("open", "by_action", "protected")},
            "cost": display_cost(out["cost"]), "cost_usd": out["cost"]}


def cmd_analyse(args) -> None:
    from engine import service
    _ensure_schema()
    _print(_short_daily(service.run_daily()))


def api_available() -> bool:
    try:
        return importlib.util.find_spec("api.main") is not None
    except (ImportError, ValueError):
        return False


def serve(host: str, port: int) -> None:
    if not api_available():
        print("The API is not built yet (api/main.py arrives in Phase 6); nothing to serve.")
        return
    import uvicorn
    print(f"serving api.main:app on http://{host}:{port}  (dashboard at /, JSON API under /api, docs at /docs)")
    uvicorn.run("api.main:app", host=host, port=port, reload=False, workers=1)


def cmd_serve(args) -> None:
    _ensure_schema()
    serve(args.host, args.port)


def run_demo(fast_forward: int = 0, start: dt.date | None = None, log=print, seed: bool = False) -> dict:
    """Fresh DB and simulated account -> collect -> daily job -> ``fast_forward`` x
    (advance one simulated day, collect, daily job). Returns ``service.describe_db()``.

    With ``aws.adapter: boto3`` (real AWS or an ``aws.endpoint_url`` emulator): fresh DB ->
    collect -> daily job on the wall clock (no fast-forward); ``seed=True`` first seeds the
    emulator with ``localstack-seed`` (endpoint only)."""
    from db.init import init_db
    from engine import service
    cfg = get_config()
    if cfg.aws.adapter != "simulated":
        return _run_demo_boto3(cfg, fast_forward, log, seed)
    init_db(cfg.db.url, drop=True)
    p = service.sim_state_path(cfg)
    if p is not None and p.exists():
        p.unlink()
    rt = service.configure(cfg, start=start, fresh=True)
    log(f"simulated account starts {rt.adapter.today()} (trace {rt.adapter.to_trace_time(rt.now()).date()}), "
        f"data until {rt.adapter.data_end.date()}")
    c = service.run_collect()
    log(f"collect: {c['new_metrics']} metric rows, resources {c['resources']}")
    d = service.run_daily()
    log(f"daily {d['run_date']}: {d['predicted_state_counts']} | open recs {d['recommendations']['by_action']} | "
        f"{money_line(d['cost'])}")
    for _ in range(fast_forward):
        d = service.run_daily(advance_days=1, collect=True)
        log(f"daily {d['run_date']}: +{d['collect']['new_metrics']} rows | {d['predicted_state_counts']} | "
            f"open recs {d['recommendations']['by_action']} | {money_line(d['cost'])}")
    return service.describe_db()


def _run_demo_boto3(cfg, fast_forward: int, log, seed: bool) -> dict:
    from db.init import init_db
    from engine import service
    if fast_forward:
        raise SystemExit("--fast-forward needs the simulated adapter (the boto3 adapter runs on the wall clock)")
    if seed:
        if not cfg.aws.endpoint_url:
            raise SystemExit("--seed needs an emulator endpoint (--endpoint-url); it never seeds real AWS")
        from cloudopt.aws.localstack_seed import Seeder
        sd = Seeder(cfg.aws.endpoint_url, region=cfg.aws.region,
                    protected_tag=(cfg.aws.protected_tag.key, cfg.aws.protected_tag.value)).seed()
        log(f"seeded {cfg.aws.endpoint_url}: {len(sd['instances'])} instances, "
            f"{sd['metrics']['datapoints']} new datapoints ({sd['metrics']['source']})")
    init_db(cfg.db.url, drop=True)
    rt = service.configure(cfg, fresh=True)
    where = cfg.aws.endpoint_url or f"AWS {cfg.aws.region}"
    log(f"boto3 adapter on {where}, clock {rt.now().isoformat(timespec='seconds')} (wall clock)")
    c = service.run_collect()
    log(f"collect: {c['new_metrics']} metric rows, resources {c['resources']}")
    if c.get("price_sources"):
        log(f"prices: {c['price_sources']}")
    d = service.run_daily()
    log(f"daily {d['run_date']}: {d['predicted_state_counts']} | open recs {d['recommendations']['by_action']} | "
        f"{money_line(d['cost'])}")
    return service.describe_db()


def cmd_demo(args) -> None:
    start = dt.date.fromisoformat(args.start) if args.start else None
    out = run_demo(args.fast_forward, start, seed=args.seed)
    m = display_money()
    out["cost_history"] = [display_cost(c, m) for c in out["cost_history"]]
    _print(out)
    if args.no_serve:
        return
    serve(args.host, args.port)


def cmd_scheduler(args) -> None:
    from cloudopt.scheduler import build_scheduler
    _ensure_schema()
    sched = build_scheduler(blocking=True)
    for j in sched.get_jobs():
        print(f"job {j.id}: {j.trigger}")
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        pass


def cmd_localstack_seed(args) -> None:
    from cloudopt.aws.localstack_seed import run
    try:
        _print(run(args))
    except ValueError as e:
        raise SystemExit(str(e))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m cloudopt", description="CloudOpt platform commands")
    sub = ap.add_subparsers(dest="command", required=True)
    aws = argparse.ArgumentParser(add_help=False)
    aws.add_argument("--adapter", choices=["simulated", "boto3"],
                     help="override config aws.adapter for this run")
    aws.add_argument("--endpoint-url", dest="endpoint_url",
                     help="AWS-compatible endpoint (LocalStack / moto server), implies --adapter boto3")
    p = sub.add_parser("init", help="create the database schema", parents=[aws])
    p.add_argument("--drop", action="store_true", help="drop existing tables first")
    p.set_defaults(func=cmd_init)
    sub.add_parser("collect", help="collect inventory and metrics once", parents=[aws]).set_defaults(func=cmd_collect)
    sub.add_parser("analyse", help="analysis + recommendations + cost for today",
                   parents=[aws]).set_defaults(func=cmd_analyse)

    def net(p):
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8000)
    p = sub.add_parser("demo", help="seed a fresh demo database from the configured adapter, then serve",
                       parents=[aws])
    p.add_argument("--fast-forward", type=int, default=0, metavar="N",
                   help="advance the simulated clock N days, collecting and analysing each day")
    p.add_argument("--start", help="simulated start day YYYY-MM-DD (default: latest week-aligned day <= today)")
    p.add_argument("--seed", action="store_true",
                   help="boto3 + --endpoint-url only: run localstack-seed on the emulator first")
    p.add_argument("--no-serve", action="store_true", help="do not start the API afterwards")
    net(p)
    p.set_defaults(func=cmd_demo)
    p = sub.add_parser("serve", help="start the API", parents=[aws])
    net(p)
    p.set_defaults(func=cmd_serve)
    sub.add_parser("scheduler", help="run the scheduled jobs (blocking)",
                   parents=[aws]).set_defaults(func=cmd_scheduler)
    from cloudopt.aws.localstack_seed import add_arguments
    p = sub.add_parser("localstack-seed", help="seed LocalStack / moto server with a demo account (never real AWS)")
    add_arguments(p)
    p.set_defaults(func=cmd_localstack_seed)
    return ap


def apply_aws_overrides(args, env=os.environ) -> None:
    """``--adapter`` / ``--endpoint-url`` -> ``CLOUDOPT_AWS__*`` for this process (and the API it serves)."""
    adapter = getattr(args, "adapter", None)
    endpoint = getattr(args, "endpoint_url", None)
    if getattr(args, "func", None) is cmd_localstack_seed:
        return                                       # the seed reads --endpoint-url itself
    if endpoint:
        env["CLOUDOPT_AWS__ENDPOINT_URL"] = endpoint
        adapter = adapter or "boto3"
    if adapter:
        env["CLOUDOPT_AWS__ADAPTER"] = adapter
    if adapter or endpoint:
        get_config.cache_clear()


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    apply_aws_overrides(args)
    args.func(args)


if __name__ == "__main__":
    main(sys.argv[1:])
