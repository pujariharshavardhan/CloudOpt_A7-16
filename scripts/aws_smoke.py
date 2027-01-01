"""T4.4-AWS: read-only smoke test of the real Boto3 adapter. **Never performs an action.**

    python scripts/aws_smoke.py                                   # real AWS (aws configure credentials)
    python scripts/aws_smoke.py --endpoint-url http://localhost:4566   # LocalStack / moto server
    python scripts/aws_smoke.py --region ap-south-1 --instance-id i-0abc... [--json]

Steps, all through ``cloudopt.aws.boto3_adapter.Boto3Adapter`` (the platform's code path):
1. list EC2 instances, EBS volumes and Elastic IPs (describe_* calls);
2. fetch the last hour of 5-minute CPU (GetMetricData) for one running instance
   (``--instance-id`` or the first running one);
3. print one on-demand price for that instance's type: Pricing API on real AWS, or the bundled
   table when the Pricing API fails / an endpoint is set (the emulators do not implement it),
   with the source printed.

Works with the read-only IAM policy in ``docs/iam_policy.json``. Record the output of the real
AWS run in ``docs/aws_smoke_output.md`` (T4.4-AWS Verify).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloudopt.aws.boto3_adapter import Boto3Adapter  # noqa: E402
from cloudopt.config import get_config  # noqa: E402


def smoke(endpoint_url: str | None = None, region: str | None = None, instance_id: str | None = None,
          now: dt.datetime | None = None, adapter: Boto3Adapter | None = None) -> dict:
    cfg = get_config()
    region = region or cfg.aws.region
    a = adapter or Boto3Adapter(region=region, endpoint_url=endpoint_url,
                                metric_chunk_hours=1.0 if endpoint_url else None)
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    inst, vols, addrs = a.list_instances(), a.list_volumes(), a.list_addresses()
    out = {
        "target": endpoint_url or f"AWS {region}",
        "region": region,
        "instances": [{"id": i.instance_id, "type": i.instance_type, "state": i.state, "name": i.name,
                       "vcpu": i.vcpu, "memory_gb": i.memory_gb} for i in inst],
        "volumes": [{"id": v.volume_id, "type": v.volume_type, "size_gb": v.size_gb, "state": v.state,
                     "unattached": v.unattached} for v in vols],
        "addresses": [{"allocation_id": x.allocation_id, "public_ip": x.public_ip,
                       "associated": x.associated} for x in addrs],
        "cpu_last_hour": None, "price": None,
    }
    running = [i for i in inst if i.state == "running"]
    pick = next((i for i in inst if i.instance_id == instance_id), None) if instance_id else \
        (running[0] if running else None)
    if pick is not None:
        rows = a.get_metrics([pick.instance_id], now - dt.timedelta(hours=1), now)
        out["cpu_last_hour"] = {"instance_id": pick.instance_id, "samples": len(rows),
                                "points": [{"t": r.timestamp.isoformat(timespec="minutes"),
                                            "cpu_avg": r.cpu_avg, "cpu_max": r.cpu_max} for r in rows]}
        price = a.hourly_price(pick.instance_type)
        src = a.price_source("ec2", pick.instance_type)
        note = {"pricing-api": "AWS Pricing API",
                "bundled": "bundled table cloudopt/aws/prices_us_east_1.json "
                           + ("(Pricing API is not emulated)" if endpoint_url else "(Pricing API failed / empty)"),
                "none": "no price found"}.get(src, src)
        out["price"] = {"instance_type": pick.instance_type, "usd_per_hour": price, "source": src, "note": note}
    return out


def render(o: dict) -> str:
    lines = [f"CloudOpt read-only smoke test -> {o['target']}  (no actions are performed)", ""]
    lines.append(f"EC2 instances: {len(o['instances'])}")
    for i in o["instances"]:
        lines.append(f"  {i['id']:<22} {i['type']:<11} {i['state']:<9} {i['vcpu']} vCPU {i['memory_gb']} GiB  {i['name'] or ''}")
    lines.append(f"EBS volumes: {len(o['volumes'])}  (unattached: {sum(v['unattached'] for v in o['volumes'])})")
    for v in o["volumes"]:
        lines.append(f"  {v['id']:<22} {v['type']:<4} {v['size_gb']:>5} GB  {v['state']}")
    lines.append(f"Elastic IPs: {len(o['addresses'])}  (unassociated: {sum(not x['associated'] for x in o['addresses'])})")
    for x in o["addresses"]:
        lines.append(f"  {x['allocation_id']:<26} {x['public_ip']:<15} {'associated' if x['associated'] else 'unassociated'}")
    c = o["cpu_last_hour"]
    if c is None:
        lines.append("CPU: no running instance to read")
    else:
        lines.append(f"CPU last hour for {c['instance_id']}: {c['samples']} five-minute samples")
        for p in c["points"]:
            lines.append(f"  {p['t']}  avg {p['cpu_avg']}  max {p['cpu_max']}")
    p = o["price"]
    if p:
        lines.append(f"Price {p['instance_type']}: {p['usd_per_hour']} USD/h  [{p['note']}]")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Read-only smoke test of the Boto3 adapter (T4.4-AWS)")
    ap.add_argument("--endpoint-url", help="AWS-compatible endpoint (LocalStack / moto server); default: "
                                           "config aws.endpoint_url, else real AWS")
    ap.add_argument("--region", help="default: config aws.region")
    ap.add_argument("--instance-id", help="instance to read CPU for (default: first running)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = ap.parse_args(argv)
    o = smoke(args.endpoint_url or get_config().aws.endpoint_url, args.region, args.instance_id)
    print(json.dumps(o, indent=2) if args.json else render(o))


if __name__ == "__main__":
    main()
