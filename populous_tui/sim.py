"""Populous-style simulation — heightmap, tribes, walkers, mana.

Clean-room from public documentation (original game manual, Wikipedia,
Peter Molyneux interviews). No EA/Bullfrog source was consulted. See
DECISIONS.md for the high-level design.

Terrain model:
- 2D grid of int heights, 0..8.
- Habitable: height in [HABIT_MIN, HABIT_MAX] AND slope-flat (all 4
  neighbours within 1 step).
- Water: height in [0, 1]. Walkers drown if their tile drops to water.
- Rock: height >= 7. Walkers can path, huts cannot spawn.

Unit model:
- Walkers belong to a side (PLAYER / AI). They wander randomly, settle
  on habitable flat plots, and transform into huts.
- Huts periodically spawn new walkers up to a per-hut cap set by plot
  size at settlement time.
- Combat is resolved in-place when two opposing walkers occupy adjacent
  tiles: each rolls HP; loser is removed or converts.

Mana:
- Each side accrues mana proportional to habitable land it "owns" (by
  closest hut — simple Voronoi). Spent on terrain ops and divine powers.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional

# ---- Sides ------------------------------------------------------------

SIDE_NEUTRAL = 0
SIDE_PLAYER = 1
SIDE_AI = 2

SIDE_NAME = {SIDE_NEUTRAL: "neutral", SIDE_PLAYER: "player", SIDE_AI: "ai"}

# ---- Height constants -------------------------------------------------

MAX_HEIGHT = 8
MIN_HEIGHT = 0
HABIT_MIN = 2
HABIT_MAX = 6
WATER_MAX = 1      # height <= WATER_MAX is water
ROCK_MIN = 7       # height >= ROCK_MIN is rock/snow

# ---- Tile swamp flag --------------------------------------------------
#
# Tiles marked as swamp kill walkers that step on them (one-shot —
# swamp clears after the kill). This is the "swamp" divine power.

# ---- Tool results -----------------------------------------------------

TOOLRESULT_OK = 1
TOOLRESULT_FAILED = 0
TOOLRESULT_NO_MANA = -2
TOOLRESULT_OUT_OF_BOUNDS = -3
TOOLRESULT_BLOCKED = -4

# ---- Divine powers ----------------------------------------------------

POWER_RAISE = "raise"
POWER_LOWER = "lower"
POWER_EARTHQUAKE = "earthquake"
POWER_FLOOD = "flood"
POWER_SWAMP = "swamp"
POWER_KNIGHT = "knight"
POWER_ARMAGEDDON = "armageddon"

POWER_COST = {
    POWER_RAISE: 1,
    POWER_LOWER: 1,
    POWER_EARTHQUAKE: 50,
    POWER_FLOOD: 80,
    POWER_SWAMP: 40,
    POWER_KNIGHT: 120,
    POWER_ARMAGEDDON: 250,
}

# ---- Walker state -----------------------------------------------------

WALKER_WANDERING = 0
WALKER_SEEKING_PLOT = 1   # looking to settle
WALKER_KNIGHT = 2         # divine champion — seeks enemy huts

# ---- Directions for 4-way adjacency -----------------------------------

NEIGHBOURS_4 = ((-1, 0), (1, 0), (0, -1), (0, 1))
NEIGHBOURS_8 = ((-1, -1), (0, -1), (1, -1),
                (-1, 0),           (1, 0),
                (-1, 1),  (0, 1),  (1, 1))


# Walker/Hut use identity equality (eq=False) — we routinely call
# `list.remove(obj)` and `obj in self.walkers`, and field-based equality
# would wrongly match a different unit that happens to share all field
# values. Identity semantics are what the callers actually want.
@dataclass(eq=False)
class Walker:
    x: int
    y: int
    side: int
    hp: int = 10
    state: int = WALKER_WANDERING
    # Counts down between moves — keeps things from twitching.
    move_cooldown: int = 0
    # For knights, a persistent target hut index.
    target_hut: int = -1


@dataclass(eq=False)
class Hut:
    x: int
    y: int
    side: int
    capacity: int          # total walkers this hut can spawn
    spawned: int = 0       # how many it has produced
    spawn_cooldown: int = 0
    # Size of the flat plot that supported settlement (1..3).
    plot_size: int = 1


@dataclass
class Scenario:
    name: str
    width: int
    height: int
    player_start: tuple[int, int]
    ai_start: tuple[int, int]
    initial_walkers: int = 5
    # Starting mana for both sides — gives the player something to try.
    initial_mana: int = 20


SCENARIOS: dict[str, Scenario] = {
    "small": Scenario(
        name="Small Island",
        width=20, height=20,
        player_start=(4, 4),
        ai_start=(15, 15),
        initial_walkers=4,
        initial_mana=25,
    ),
    "standard": Scenario(
        name="Standard Isle",
        width=32, height=32,
        player_start=(6, 6),
        ai_start=(25, 25),
        initial_walkers=6,
        initial_mana=30,
    ),
}


class Sim:
    """The game-state container.

    Attributes you'll see referenced from the app / QA:
    - heights: list[int], length W*H, 0..MAX_HEIGHT
    - swamp: list[bool], length W*H, one-shot swamp flag
    - owner: list[int], length W*H, closest-hut side for Voronoi
    - walkers: list[Walker]
    - huts: list[Hut]
    - mana: dict[side → int]
    - tick_count: int
    - map_serial: int — bumped on any visible state change
    - winner: int | None — set when a side is eliminated
    - log: list[str] — event messages for the TUI log
    """

    def __init__(self, scenario: str = "standard",
                 seed: Optional[int] = None) -> None:
        self.scenario_name = scenario
        scn = SCENARIOS[scenario]
        self.scenario = scn
        self.W = scn.width
        self.H = scn.height
        self._rng = random.Random(seed)

        # Terrain.
        self.heights: list[int] = [0] * (self.W * self.H)
        self.swamp: list[bool] = [False] * (self.W * self.H)
        self.owner: list[int] = [SIDE_NEUTRAL] * (self.W * self.H)
        self._generate_terrain()

        # Units.
        self.walkers: list[Walker] = []
        self.huts: list[Hut] = []
        self.mana: dict[int, int] = {
            SIDE_PLAYER: scn.initial_mana,
            SIDE_AI: scn.initial_mana,
        }

        # Spawn initial walkers around each side's start.
        self._spawn_initial(scn.player_start, SIDE_PLAYER, scn.initial_walkers)
        self._spawn_initial(scn.ai_start, SIDE_AI, scn.initial_walkers)

        # Book-keeping.
        self.tick_count: int = 0
        self.map_serial: int = 0
        self.winner: Optional[int] = None
        self.log: list[str] = []

        # Recompute ownership once at start so mana income is meaningful.
        self._recompute_ownership()

    # -------------------------------------------------------------------
    # Terrain generation
    # -------------------------------------------------------------------

    def _generate_terrain(self) -> None:
        """Make a plausible Populous-style island.

        Centre bias + randomness + smoothing. Not fractal-fancy; just
        'hills in the middle, water at edges'. Deterministic given seed.
        """
        rng = self._rng
        W, H = self.W, self.H
        cx, cy = W / 2, H / 2
        max_d = ((cx) ** 2 + (cy) ** 2) ** 0.5

        # First pass — distance-based falloff + noise.
        for y in range(H):
            for x in range(W):
                d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
                # Inland gets a base of 4-5, edges drop to water.
                base = 5 * (1 - d / max_d)
                noise = rng.uniform(-1.2, 1.2)
                h = int(round(base + noise))
                h = max(0, min(MAX_HEIGHT, h))
                self.heights[y * W + x] = h

        # Smooth once — average with neighbours. Blurs jagged noise.
        self._smooth_heights()

        # Guarantee both start positions are habitable plateau — flatten
        # a 3×3 around each to height 3.
        for sx, sy in (self.scenario.player_start, self.scenario.ai_start):
            for dy in range(-1, 2):
                for dx in range(-1, 2):
                    x, y = sx + dx, sy + dy
                    if 0 <= x < W and 0 <= y < H:
                        self.heights[y * W + x] = 3

    def _smooth_heights(self) -> None:
        W, H = self.W, self.H
        new = list(self.heights)
        for y in range(H):
            for x in range(W):
                total = self.heights[y * W + x]
                count = 1
                for dx, dy in NEIGHBOURS_4:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < W and 0 <= ny < H:
                        total += self.heights[ny * W + nx]
                        count += 1
                new[y * W + x] = total // count
        self.heights = new

    def _spawn_initial(self, pos: tuple[int, int], side: int,
                       count: int) -> None:
        """Drop `count` walkers in a small ring around `pos`."""
        px, py = pos
        placed = 0
        # Try concentric rings until enough fit.
        for r in range(0, 6):
            offsets = []
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) == r:
                        offsets.append((dx, dy))
            self._rng.shuffle(offsets)
            for dx, dy in offsets:
                if placed >= count:
                    return
                x, y = px + dx, py + dy
                if not self.in_bounds(x, y):
                    continue
                if not self.is_walkable(x, y):
                    continue
                if self.walker_at(x, y) is not None:
                    continue
                self.walkers.append(Walker(x=x, y=y, side=side))
                placed += 1
            if placed >= count:
                return

    # -------------------------------------------------------------------
    # Predicates
    # -------------------------------------------------------------------

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.W and 0 <= y < self.H

    def height_at(self, x: int, y: int) -> int:
        return self.heights[y * self.W + x]

    def is_water(self, x: int, y: int) -> bool:
        return self.height_at(x, y) <= WATER_MAX

    def is_rock(self, x: int, y: int) -> bool:
        return self.height_at(x, y) >= ROCK_MIN

    def is_walkable(self, x: int, y: int) -> bool:
        """Walkers can traverse anything except water and swamp-that-
        already-killed. Rock is technically walkable but awkward; for
        gameplay we allow it (walkers skitter across peaks)."""
        if self.is_water(x, y):
            return False
        return True

    def is_habitable(self, x: int, y: int) -> bool:
        """Habitable = flat enough + in height band + not water/rock/swamp.

        Mirrors the original's "flat square" requirement: every 4-neighbour
        must be within 1 height step.
        """
        if not self.in_bounds(x, y):
            return False
        h = self.height_at(x, y)
        if h < HABIT_MIN or h > HABIT_MAX:
            return False
        if self.swamp[y * self.W + x]:
            return False
        for dx, dy in NEIGHBOURS_4:
            nx, ny = x + dx, y + dy
            if not self.in_bounds(nx, ny):
                return False
            if abs(self.height_at(nx, ny) - h) > 1:
                return False
        return True

    def plot_size(self, x: int, y: int) -> int:
        """How big a flat habitable plot around (x,y)? Returns 1..3."""
        if not self.is_habitable(x, y):
            return 0
        best = 1
        for rad in (1, 2, 3):
            ok = True
            for dy in range(-rad, rad + 1):
                for dx in range(-rad, rad + 1):
                    if not self.is_habitable(x + dx, y + dy):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                best = rad
            else:
                break
        return best

    def walker_at(self, x: int, y: int) -> Optional[Walker]:
        for w in self.walkers:
            if w.x == x and w.y == y:
                return w
        return None

    def hut_at(self, x: int, y: int) -> Optional[Hut]:
        for h in self.huts:
            if h.x == x and h.y == y:
                return h
        return None

    # -------------------------------------------------------------------
    # Divine-power dispatch
    # -------------------------------------------------------------------

    def use_power(self, side: int, power: str,
                  x: int = 0, y: int = 0) -> int:
        """Entry point for the app's action_apply_power.

        Returns TOOLRESULT_*. `x,y` used by targeted powers.
        """
        cost = POWER_COST.get(power)
        if cost is None:
            return TOOLRESULT_FAILED
        if self.mana.get(side, 0) < cost:
            return TOOLRESULT_NO_MANA

        if power == POWER_RAISE:
            res = self._raise_lower(x, y, +1)
        elif power == POWER_LOWER:
            res = self._raise_lower(x, y, -1)
        elif power == POWER_EARTHQUAKE:
            res = self._earthquake(x, y)
        elif power == POWER_FLOOD:
            res = self._flood()
        elif power == POWER_SWAMP:
            res = self._swamp_tile(x, y)
        elif power == POWER_KNIGHT:
            res = self._spawn_knight(side)
        elif power == POWER_ARMAGEDDON:
            res = self._armageddon()
        else:
            return TOOLRESULT_FAILED

        if res == TOOLRESULT_OK:
            self.mana[side] -= cost
            self.map_serial += 1
        return res

    def _raise_lower(self, x: int, y: int, delta: int) -> int:
        if not self.in_bounds(x, y):
            return TOOLRESULT_OUT_OF_BOUNDS
        idx = y * self.W + x
        old = self.heights[idx]
        new = max(MIN_HEIGHT, min(MAX_HEIGHT, old + delta))
        if new == old:
            return TOOLRESULT_BLOCKED
        self.heights[idx] = new

        # Chain effect — ensure adjacent tiles don't form a cliff >1.
        # If we raised, pull neighbours up toward new-1. If we lowered,
        # pull neighbours down toward new+1. Recurse one ring only —
        # bigger radius was the original behaviour but chains fast.
        for dx, dy in NEIGHBOURS_8:
            nx, ny = x + dx, y + dy
            if not self.in_bounds(nx, ny):
                continue
            nidx = ny * self.W + nx
            nh = self.heights[nidx]
            if delta > 0 and nh < new - 1:
                self.heights[nidx] = new - 1
            elif delta < 0 and nh > new + 1:
                self.heights[nidx] = new + 1

        # Walker & hut reactions — drown anyone on a new water tile,
        # destroy huts whose tile is no longer habitable.
        self._react_to_terrain()
        return TOOLRESULT_OK

    def _earthquake(self, cx: int, cy: int) -> int:
        if not self.in_bounds(cx, cy):
            return TOOLRESULT_OUT_OF_BOUNDS
        rng = self._rng
        for _ in range(20):
            dx = rng.randint(-6, 6)
            dy = rng.randint(-6, 6)
            x, y = cx + dx, cy + dy
            if not self.in_bounds(x, y):
                continue
            idx = y * self.W + x
            bump = rng.choice((-2, -1, 1, 2))
            self.heights[idx] = max(MIN_HEIGHT,
                                    min(MAX_HEIGHT,
                                        self.heights[idx] + bump))
        self._react_to_terrain()
        self.log.append("Earthquake rocks the land!")
        return TOOLRESULT_OK

    def _flood(self) -> int:
        for i in range(len(self.heights)):
            if self.heights[i] > 0:
                self.heights[i] -= 1
        self._react_to_terrain()
        self.log.append("A great flood lowers the land!")
        return TOOLRESULT_OK

    def _swamp_tile(self, x: int, y: int) -> int:
        if not self.in_bounds(x, y):
            return TOOLRESULT_OUT_OF_BOUNDS
        if not self.is_habitable(x, y):
            return TOOLRESULT_BLOCKED
        self.swamp[y * self.W + x] = True
        self.log.append(f"Swamp spawns at ({x},{y})!")
        return TOOLRESULT_OK

    def _spawn_knight(self, side: int) -> int:
        # Find a free walkable tile near one of this side's huts or
        # walkers — just overlay onto any existing walker tile if need be.
        for h in self.huts:
            if h.side == side:
                for dx, dy in NEIGHBOURS_8:
                    x, y = h.x + dx, h.y + dy
                    if self.in_bounds(x, y) and self.is_walkable(x, y) \
                            and self.walker_at(x, y) is None:
                        self.walkers.append(Walker(
                            x=x, y=y, side=side, hp=40,
                            state=WALKER_KNIGHT))
                        self.log.append(f"A knight rises for "
                                        f"{SIDE_NAME[side]}!")
                        return TOOLRESULT_OK
        return TOOLRESULT_BLOCKED

    def _armageddon(self) -> int:
        # Flatten a 4-radius around map centre; pull all walkers toward it.
        cx, cy = self.W // 2, self.H // 2
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if self.in_bounds(x, y):
                    self.heights[y * self.W + x] = 3
        self._armageddon_active = True
        self.log.append("ARMAGEDDON — all walkers converge!")
        return TOOLRESULT_OK

    # -------------------------------------------------------------------
    # Terrain reactions
    # -------------------------------------------------------------------

    def _react_to_terrain(self) -> None:
        """Walkers on new water tiles drown. Huts on no-longer-habitable
        tiles collapse."""
        # Walkers.
        survivors: list[Walker] = []
        for w in self.walkers:
            if not self.is_walkable(w.x, w.y):
                # Drowned / walked off a cliff.
                self.log.append(f"A {SIDE_NAME[w.side]} walker drowns.")
                continue
            survivors.append(w)
        self.walkers = survivors

        # Huts.
        survivors_h: list[Hut] = []
        for h in self.huts:
            if not self.is_habitable(h.x, h.y):
                self.log.append(f"A {SIDE_NAME[h.side]} hut collapses.")
                continue
            survivors_h.append(h)
        self.huts = survivors_h

        self._check_victory()

    def _check_victory(self) -> None:
        if self.winner is not None:
            return
        player_alive = (
            any(w.side == SIDE_PLAYER for w in self.walkers) or
            any(h.side == SIDE_PLAYER for h in self.huts)
        )
        ai_alive = (
            any(w.side == SIDE_AI for w in self.walkers) or
            any(h.side == SIDE_AI for h in self.huts)
        )
        if not ai_alive and player_alive:
            self.winner = SIDE_PLAYER
            self.log.append("VICTORY — the AI tribe is eliminated!")
        elif not player_alive and ai_alive:
            self.winner = SIDE_AI
            self.log.append("DEFEAT — your tribe is eliminated.")
        elif not player_alive and not ai_alive:
            self.winner = SIDE_NEUTRAL
            self.log.append("A pyrrhic draw — both tribes perished.")

    # -------------------------------------------------------------------
    # Tick
    # -------------------------------------------------------------------

    _armageddon_active: bool = False

    def sim_tick(self) -> None:
        if self.winner is not None:
            return
        self.tick_count += 1
        rng = self._rng

        # Mana income every 5 ticks.
        if self.tick_count % 5 == 0:
            self._recompute_ownership()
            for side in (SIDE_PLAYER, SIDE_AI):
                income = sum(
                    1 for i, o in enumerate(self.owner) if o == side
                )
                self.mana[side] = self.mana.get(side, 0) + max(1, income // 4)

        # Walker movement every 3 ticks.
        if self.tick_count % 3 == 0:
            self._tick_walkers()

        # Hut spawn every 10 ticks.
        if self.tick_count % 10 == 0:
            self._tick_huts()

        # AI behaviour every 8 ticks.
        if self.tick_count % 8 == 0:
            self._tick_ai()

        # Combat happens every tick (walkers may have just moved adjacent).
        self._tick_combat()

        self._check_victory()
        # Map changed meaningfully at unit-tick cadence.
        if self.tick_count % 3 == 0:
            self.map_serial += 1

    # ---- Walker AI ----------------------------------------------------

    def _tick_walkers(self) -> None:
        rng = self._rng
        W, H = self.W, self.H
        # Enemy-hut index lists for knight targeting.
        player_huts = [i for i, h in enumerate(self.huts) if h.side == SIDE_PLAYER]
        ai_huts = [i for i, h in enumerate(self.huts) if h.side == SIDE_AI]

        for w in list(self.walkers):
            if w not in self.walkers:
                continue  # removed by combat earlier in loop
            if w.move_cooldown > 0:
                w.move_cooldown -= 1
                continue

            # Settle check — on a big flat plot, with no hut here, try.
            if w.state != WALKER_KNIGHT:
                ps = self.plot_size(w.x, w.y)
                # Don't settle on top of existing hut, and require a
                # reasonable plot. Also roll RNG — not every walker
                # settles on sight.
                if ps >= 1 and self.hut_at(w.x, w.y) is None \
                        and rng.random() < 0.15:
                    self._settle(w)
                    continue

            # Pick a move.
            target = None
            if w.state == WALKER_KNIGHT:
                enemies = ai_huts if w.side == SIDE_PLAYER else player_huts
                if enemies:
                    # Move toward the closest enemy hut.
                    ti = min(
                        enemies,
                        key=lambda i: abs(self.huts[i].x - w.x)
                        + abs(self.huts[i].y - w.y),
                    )
                    target = (self.huts[ti].x, self.huts[ti].y)

            if getattr(self, "_armageddon_active", False):
                target = (self.W // 2, self.H // 2)

            move = self._pick_move(w, target)
            if move is not None:
                w.x, w.y = move
                # Swamp check.
                if self.swamp[w.y * W + w.x]:
                    self.log.append(
                        f"A {SIDE_NAME[w.side]} walker sinks in the swamp!"
                    )
                    self.swamp[w.y * W + w.x] = False
                    self.walkers.remove(w)
                    continue
            w.move_cooldown = 0

    def _pick_move(self, w: Walker,
                   target: Optional[tuple[int, int]]) -> Optional[tuple[int, int]]:
        rng = self._rng
        candidates: list[tuple[int, int]] = []
        for dx, dy in NEIGHBOURS_4:
            nx, ny = w.x + dx, w.y + dy
            if not self.in_bounds(nx, ny):
                continue
            if not self.is_walkable(nx, ny):
                continue
            # Disallow stacking two walkers of SAME side on one tile.
            other = self.walker_at(nx, ny)
            if other is not None and other.side == w.side:
                continue
            # Disallow stepping through huts (your own) — skip hut tiles.
            h = self.hut_at(nx, ny)
            if h is not None and h.side == w.side:
                continue
            candidates.append((nx, ny))
        if not candidates:
            return None
        if target is None:
            return rng.choice(candidates)
        tx, ty = target
        # Pick the candidate that minimises Manhattan distance to target.
        return min(candidates,
                   key=lambda c: abs(c[0] - tx) + abs(c[1] - ty))

    def _settle(self, w: Walker) -> None:
        ps = self.plot_size(w.x, w.y)
        capacity = 2 + 2 * ps     # 1→4, 2→6, 3→8
        self.huts.append(Hut(
            x=w.x, y=w.y, side=w.side,
            capacity=capacity, plot_size=ps,
            spawn_cooldown=5,
        ))
        self.log.append(
            f"A {SIDE_NAME[w.side]} walker builds a hut at ({w.x},{w.y})."
        )
        # Walker is consumed.
        self.walkers.remove(w)

    # ---- Hut spawning -------------------------------------------------

    def _tick_huts(self) -> None:
        rng = self._rng
        for h in self.huts:
            if h.spawn_cooldown > 0:
                h.spawn_cooldown -= 1
                continue
            if h.spawned >= h.capacity:
                continue
            # Spawn a walker at an empty adjacent tile.
            for dx, dy in NEIGHBOURS_4:
                nx, ny = h.x + dx, h.y + dy
                if not self.in_bounds(nx, ny):
                    continue
                if not self.is_walkable(nx, ny):
                    continue
                if self.walker_at(nx, ny) is not None:
                    continue
                other_hut = self.hut_at(nx, ny)
                if other_hut is not None:
                    continue
                self.walkers.append(Walker(x=nx, y=ny, side=h.side))
                h.spawned += 1
                h.spawn_cooldown = 6
                break

    # ---- Combat -------------------------------------------------------

    def _tick_combat(self) -> None:
        rng = self._rng
        # Index walkers by position for O(1) lookup.
        by_pos: dict[tuple[int, int], Walker] = {
            (w.x, w.y): w for w in self.walkers
        }
        already_fought: set[int] = set()
        for w in list(self.walkers):
            if id(w) in already_fought:
                continue
            if w not in self.walkers:
                continue
            for dx, dy in NEIGHBOURS_4:
                other = by_pos.get((w.x + dx, w.y + dy))
                if other is None or other.side == w.side:
                    continue
                if id(other) in already_fought:
                    continue
                # Resolve — each deals 1d6 damage.
                d1 = rng.randint(1, 6)
                d2 = rng.randint(1, 6)
                w.hp -= d2
                other.hp -= d1
                if w.hp <= 0 and other.hp <= 0:
                    # Both die.
                    self.walkers.remove(w)
                    if other in self.walkers:
                        self.walkers.remove(other)
                elif w.hp <= 0:
                    # Conversion roll.
                    if rng.random() < 0.3:
                        w.side = other.side
                        w.hp = 5
                        self.log.append(
                            f"A walker is converted to "
                            f"{SIDE_NAME[other.side]}!"
                        )
                    else:
                        self.walkers.remove(w)
                elif other.hp <= 0:
                    if rng.random() < 0.3:
                        other.side = w.side
                        other.hp = 5
                        self.log.append(
                            f"A walker is converted to "
                            f"{SIDE_NAME[w.side]}!"
                        )
                    else:
                        self.walkers.remove(other)
                already_fought.add(id(w))
                already_fought.add(id(other))
                break

    # ---- Ownership (Voronoi) ------------------------------------------

    def _recompute_ownership(self) -> None:
        W, H = self.W, self.H
        for y in range(H):
            for x in range(W):
                if not self.is_habitable(x, y):
                    self.owner[y * W + x] = SIDE_NEUTRAL
                    continue
                best_side = SIDE_NEUTRAL
                best_d = 10_000
                for h in self.huts:
                    d = abs(h.x - x) + abs(h.y - y)
                    if d < best_d:
                        best_d = d
                        best_side = h.side
                # If no huts exist yet (early game), fall back to walker
                # proximity so the player at least has *some* mana.
                if not self.huts:
                    for w in self.walkers:
                        d = abs(w.x - x) + abs(w.y - y)
                        if d < best_d:
                            best_d = d
                            best_side = w.side
                # Distance cap — tiles too far from anyone are neutral.
                if best_d > 8:
                    best_side = SIDE_NEUTRAL
                self.owner[y * W + x] = best_side

    # ---- AI opponent --------------------------------------------------

    def _tick_ai(self) -> None:
        rng = self._rng
        # Cheap AI — if it has mana, occasionally drop an earthquake
        # near the player's centroid, and occasionally raise/lower to
        # cut the player off.
        ai_mana = self.mana.get(SIDE_AI, 0)
        player_positions = [
            (w.x, w.y) for w in self.walkers if w.side == SIDE_PLAYER
        ]
        if not player_positions:
            return
        px = sum(p[0] for p in player_positions) // len(player_positions)
        py = sum(p[1] for p in player_positions) // len(player_positions)

        # 20% chance each AI tick to do *something*.
        if rng.random() < 0.2:
            if ai_mana >= POWER_COST[POWER_EARTHQUAKE] and rng.random() < 0.3:
                self.use_power(SIDE_AI, POWER_EARTHQUAKE, px, py)
            elif ai_mana >= POWER_COST[POWER_FLOOD] and rng.random() < 0.2:
                self.use_power(SIDE_AI, POWER_FLOOD)
            elif ai_mana >= 5:
                # Lower a random tile on the player side.
                dx = rng.randint(-2, 2)
                dy = rng.randint(-2, 2)
                # 5 uses means we can afford a few cheap ops.
                self.use_power(SIDE_AI, POWER_LOWER, px + dx, py + dy)
                self.use_power(SIDE_AI, POWER_LOWER, px + dx, py + dy)

    # -------------------------------------------------------------------
    # Convenience counts
    # -------------------------------------------------------------------

    def walkers_for(self, side: int) -> int:
        return sum(1 for w in self.walkers if w.side == side)

    def huts_for(self, side: int) -> int:
        return sum(1 for h in self.huts if h.side == side)

    def owned_tiles(self, side: int) -> int:
        return sum(1 for o in self.owner if o == side)
