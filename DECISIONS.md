# Populous TUI — Design Decisions

Judgment calls made during the build, with rationale. Keep tight so future
readers see *why* something diverges from the simcity-tui / julius-tui
reference tracks.

## 1. Clean-room Python, not a port of Bullfrog's 1989 assembly

**Upstream reality:**
- Populous 1 (1989) is Bullfrog/EA proprietary. The original 68k/x86 asm
  binaries ship with copyrighted art+sound. EA has not released source.
- There is no open-source Populous engine equivalent to Micropolis. A
  short-lived FOSS clone called "populous-like" / "Powermonger-clone"
  exists but is abandoned and SDL-coupled.
- A couple of JS fan-reimplementations exist as reference for mechanics
  (what Bullfrog's own manual + interviews already documented).

**Decision:** clean-room Python reimplementation from public design
documentation (original game manual, interviews with Peter Molyneux,
Wikipedia-tier mechanics descriptions). No EA/Bullfrog binaries touched.

This matches the skill's **Pattern 4** (clean-room Python reimplementation)
and is the same path used by `julius-tui` (Julius needed commercial
Caesar III assets) and `crimson-fields-tui` (SDL-coupled C++).

No `vendor/` tree here — there's nothing licensable to vendor. All
constants/tables come from public documentation and my own numbers
chosen to feel like the original at terminal scale.

## 2. Top-down heightmap, not isometric

Real Populous is isometric with per-vertex height interpolation (diamond
tiles that tilt to show slopes). A terminal can't show smooth height
ramps. Two options considered:

- **Isometric ASCII** — expensive vertical space, each tile needs 2+ rows
  to distinguish heights, cursor becomes hard to place.
- **Top-down with height glyph** — one cell per tile, glyph + colour
  encode (height, terrain, walker, building). Used here.

Height is shown via:
- Base glyph pair per height class (deep-water `~≈` → shallow `∼·` →
  sand `.,` → grass `"'` → hills `^∧` → rock `▲△` → snow `▓█`).
- Brightness ramp: dim at low elevations, bright at peaks.
- Buildings and walkers overlay the terrain cell.

## 3. Map size: 32×32 (target), 20×20 "small" scenario

Original Populous is 128×128. Pure-Python with walker AI won't hit that
at 10 Hz. We pick **32×32** for the standard match (fast tick, readable
at terminal sizes), with a **20×20 "small" scenario** for the MVP
playable target per the task brief.

Both sides spawn symmetrically — player at top-left quadrant, AI at
bottom-right — so the symmetry axis is the `(x == y)` diagonal.

## 4. Terrain manipulation is the whole core

Raise / lower is the verb. Click a tile, spend mana, the tile's height
goes ±1. Adjacent tiles more than 1 step away get flattened toward the
new height (the chain effect — lowering a peak levels the slopes
around it).

- **Habitable** = height in [2, 6] AND all 4 neighbours are within 1
  height step (slope-flat enough).
- **Water** = height in [0, 1], no walkers can enter.
- **Rock/snow** = height >= 7, no huts but walkers can path across.

Raising land beneath enemy walkers doesn't kill them — it just makes
the area uninhabitable and they'll migrate. Lowering land to water
drowns them (classic Populous move).

## 5. Tribes, walkers, huts

- Each side has `walkers` (wandering units) + `huts` (buildings).
- A wandering walker that finds a habitable flat plot of size N settles
  and builds a hut. Hut size scales with the surrounding flat area —
  larger plots produce bigger huts that hold more people.
- Huts tick-produce more walkers up to a population cap proportional
  to hut size.
- When two enemy walkers meet, combat resolves instantly (simple HP
  comparison; loser converts or dies with a ~30% conversion rate).

## 6. Mana: owned-habitable-land income

Per tick, each side gains mana proportional to the count of habitable
tiles it "owns" (tiles in its Voronoi region — closest to its huts).
Spent on:
- Terrain raise/lower: **1 mana** per tile.
- Divine powers: tiered thresholds (see below).

## 7. Divine powers (MVP: 2, all for polish phase)

Required for the final stage deliverable (at least 2 implemented):

| Power      | Mana | Effect                                           |
|------------|------|--------------------------------------------------|
| Earthquake | 50   | Randomly bump 20 tiles ±2 height in a 6-radius.  |
| Flood      | 80   | Lower every tile on the map by 1 (global).       |
| Swamp      | 40   | Turn one flat tile into swamp; kills walkers on it. |
| Knight     | 120  | Spawn a super-walker that seeks enemy huts.      |
| Armageddon | 250  | Flatten centre of map, all walkers converge.     |

**MVP implements:** `earthquake` + `flood`. Rest stub in as phased polish.

## 8. AI opponent

Symmetric reactive AI:
- Reads the tick count of player's recent terrain actions.
- Each AI tick: if its walker count is behind player, builds a hut on
  its nearest flat plot (free — doesn't cost AI mana, matches the way
  original Populous CPU plays).
- When AI mana > threshold, fires flood or earthquake near the player
  population centroid.
- AI doesn't cheat on perfect information — pathfinds to the nearest
  player walker it can "see" (within 8 tiles of any AI walker).

## 9. Tick cadence

- TUI tick: `set_interval(0.1, tick)` → 10 Hz.
- Sim sub-tick: 1 per TUI tick. No separate "sub-tick" — the game is
  simple enough per step.
- Mana income: every 5 ticks.
- Walker move: every 3 ticks (otherwise they sprint).
- Animation frame: `set_interval(0.5, advance_animation)` — water
  ripples + walker flicker.

## 10. Win condition

Game ends when one side's walker count hits 0 (and they have no huts
to spawn more). Modal shows winner. Optional "converted to your side"
path — when the conversion RNG fires, the walker's `side` flips.

## 11. Rendering & perf

Same architecture as julius-tui:
- `ScrollView` subclass with `render_line(y)`.
- Viewport-crop by iterating only `scroll_x` → `scroll_x + width`.
- Pre-parse `rich.style.Style` once per class.
- Run-length same-style segments.
- Refresh only when `sim.map_serial` changes (bumped on any terrain or
  walker edit).

At 32×32, perf is not tight. Keep the patterns anyway — the harness
regression checks depend on them.

## 12. No audio, no REST API, no LLM advisor in this build

The brief is:
> Playable small-map scenario with terrain raise/lower + at least 2
> divine powers + walkers + combat + mana tracker + powers menu +
> pause + game-over modals.

That maps to Stage 1-6 + light Phase A polish. Stages 6 phases C
(agent API) / D (sound) / G (advisor) are **explicitly deferred** —
the skill's phased-polish list, not MVP requirements. If time
permits later, they follow the julius-tui / simcity-tui recipes
verbatim.
