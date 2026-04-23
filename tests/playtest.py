"""Headless playtest — runs the sim for N ticks and prints a summary.

Useful for seeing whether one tribe naturally dominates at a given seed.

    python -m tests.playtest [ticks] [seed]
"""

from __future__ import annotations

import sys

from populous_tui import sim


def main() -> int:
    ticks = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    scenario = "small"

    s = sim.Sim(scenario=scenario, seed=seed)
    print(f"playtest: {scenario} seed={seed} for {ticks} ticks")

    for t in range(ticks):
        s.sim_tick()
        if s.winner is not None:
            print(f"tick {t}: game over, winner={sim.SIDE_NAME[s.winner]}")
            break
        if t % 50 == 0:
            print(
                f"t{t:4d}  you {s.walkers_for(sim.SIDE_PLAYER):>3}w "
                f"{s.huts_for(sim.SIDE_PLAYER):>2}h  "
                f"mana {s.mana[sim.SIDE_PLAYER]:>4}  "
                f"enemy {s.walkers_for(sim.SIDE_AI):>3}w "
                f"{s.huts_for(sim.SIDE_AI):>2}h  "
                f"mana {s.mana[sim.SIDE_AI]:>4}"
            )

    print("\nfinal:")
    print(f"  player  walkers={s.walkers_for(sim.SIDE_PLAYER)} "
          f"huts={s.huts_for(sim.SIDE_PLAYER)} mana={s.mana[sim.SIDE_PLAYER]}")
    print(f"  ai      walkers={s.walkers_for(sim.SIDE_AI)} "
          f"huts={s.huts_for(sim.SIDE_AI)} mana={s.mana[sim.SIDE_AI]}")
    print(f"  winner: {sim.SIDE_NAME[s.winner] if s.winner is not None else 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
