"""Command line entry point: ``mevsim run basic_v2 --seed 1 --duration 3600``."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from mevsim.metrics import blocks_frame, receipts_frame, summary
from mevsim.scenarios import SCENARIOS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mevsim")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a scenario")
    run.add_argument("scenario", choices=sorted(SCENARIOS))
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--duration", type=int, default=3600, help="simulated seconds")
    run.add_argument("--traders", type=int, default=20)
    run.add_argument("--ordering", choices=["priority", "fifo"], default="priority")
    run.add_argument("--out", type=Path, default=None, help="directory for CSV outputs")
    args = parser.parse_args(argv)

    sim = SCENARIOS[args.scenario](
        seed=args.seed,
        duration_s=args.duration,
        n_traders=args.traders,
        ordering=args.ordering,
    )
    t0 = time.perf_counter()
    sim.run()
    wall = time.perf_counter() - t0

    stats = summary(sim.chain)
    stats["wall_clock_s"] = round(wall, 3)
    print(json.dumps(stats, indent=2))

    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        blocks_frame(sim.chain).to_csv(args.out / "blocks.csv", index=False)
        receipts_frame(sim.chain).to_csv(args.out / "receipts.csv", index=False)
        sim.kernel.event_log_frame().to_csv(args.out / "events.csv", index=False)
        print(f"wrote CSVs to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
