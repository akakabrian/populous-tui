"""Entry point — `python populous.py [scenario]`.

Scenarios:
  small     20×20 map, player vs AI, MVP target from the brief
  standard  32×32 map, default
"""

from __future__ import annotations

import argparse

from populous_tui.app import run


def main() -> None:
    p = argparse.ArgumentParser(prog="populous-tui")
    p.add_argument("scenario", nargs="?", default="standard",
                   choices=["small", "standard"],
                   help="scenario size (default: standard)")
    p.add_argument("--seed", type=int, default=None,
                   help="RNG seed for reproducible maps")
    args = p.parse_args()
    run(scenario=args.scenario, seed=args.seed)


if __name__ == "__main__":
    main()
