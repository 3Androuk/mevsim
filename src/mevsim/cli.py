"""Command line entry point.

mevsim run cex_arb_v2 --seed 1 --duration 3600 -p sigma=1.0 -p n_arbs=2 --out results/
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from mevsim.metrics import blocks_frame, receipts_frame
from mevsim.scenarios import SCENARIOS


def _parse_value(raw: str):
    low = raw.lower()
    if low in {"true", "false"}:
        return low == "true"
    for cast in (int, float):
        try:
            return cast(raw)
        except ValueError:
            pass
    return raw


def _parse_params(items: list[str]) -> dict:
    params = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            raise SystemExit(f"bad -p {item!r}: expected key=value")
        params[key] = _parse_value(value)
    return params


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mevsim")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a scenario")
    run.add_argument("scenario", choices=sorted(SCENARIOS))
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--duration", type=int, default=3600, help="simulated seconds")
    run.add_argument(
        "-p", "--param", action="append", default=[], help="scenario parameter key=value"
    )
    run.add_argument("--out", type=Path, default=None, help="directory for CSV outputs")
    args = parser.parse_args(argv)

    sim = SCENARIOS[args.scenario](
        seed=args.seed, duration_s=args.duration, **_parse_params(args.param)
    )
    t0 = time.perf_counter()
    sim.run()
    wall = time.perf_counter() - t0

    stats = sim.summary()
    stats["wall_clock_s"] = round(wall, 3)
    print(json.dumps(stats, indent=2))

    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        blocks_frame(sim.chain).to_csv(args.out / "blocks.csv", index=False)
        receipts_frame(sim.chain).to_csv(args.out / "receipts.csv", index=False)
        sim.kernel.event_log_frame().to_csv(args.out / "events.csv", index=False)
        if sim.oracle is not None:
            sim.markouts().to_csv(args.out / "markouts.csv", index=False)
            sim.tracking().to_csv(args.out / "tracking.csv", index=False)
        print(f"wrote CSVs to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
