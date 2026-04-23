"""Hot-path benchmarks.

Run:  python -m tests.perf
"""

from __future__ import annotations

import asyncio
import time

from populous_tui import sim
from populous_tui.app import PopulousApp


def bench(label: str, fn, iters: int = 1) -> None:
    fn()  # warm-up
    t0 = time.perf_counter()
    for _ in range(iters):
        fn()
    dt = (time.perf_counter() - t0) / iters
    print(f"  {label:<40} {dt*1000:8.3f} ms/iter")


def main() -> None:
    print("populous-tui perf baseline")
    print("-" * 60)

    # 1. sim_tick
    s = sim.Sim(seed=7)
    bench("sim_tick (initial state)", s.sim_tick, iters=200)

    # 2. recompute_ownership (quadratic in tiles × huts)
    s2 = sim.Sim(scenario="standard", seed=7)
    bench("recompute_ownership (32x32)",
          s2._recompute_ownership, iters=100)

    # 3. render_line
    async def bench_render():
        app = PopulousApp(scenario="standard", seed=7)
        async with app.run_test(size=(180, 60)) as pilot:
            await pilot.pause()
            mv = app.map_view

            def render_all() -> None:
                for y in range(32):
                    mv.render_line(y)

            bench("render_line × 32 rows", render_all, iters=100)

    asyncio.run(bench_render())


if __name__ == "__main__":
    main()
