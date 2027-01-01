"""Seed LocalStack / moto server with the CloudOpt demo account (T4.5-LocalStack).

    python scripts/localstack_seed.py --endpoint-url http://localhost:4566 [--reset]

Same as ``python -m cloudopt localstack-seed``; see ``cloudopt/aws/localstack_seed.py`` and
``docs/LOCALSTACK.md``. Refuses to run without an endpoint (never touches real AWS).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloudopt.aws.localstack_seed import build_parser, run  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    import json
    args = build_parser("python scripts/localstack_seed.py").parse_args(argv)
    try:
        print(json.dumps(run(args), indent=2, default=str))
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
