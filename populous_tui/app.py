"""Textual app — 4-panel Populous TUI.

Architecture follows julius-tui / simcity-tui:
- ScrollView MapView with render_line(y) + pre-parsed Style cache
- Static side panels with memoised refresh_panel()
- App owns a 10 Hz tick timer + a 2 Hz animation timer

Powers are selected by number key; cursor targeting via arrows + enter.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.geometry import Region, Size
from textual.message import Message
from textual.reactive import reactive
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widgets import Footer, Header, RichLog, Static

from . import sim, tiles
from .screens import GameOverScreen, HelpScreen, LegendScreen, TutorialScreen


# ---- Power palette ----------------------------------------------------

@dataclass(frozen=True)
class PowerDef:
    key: str
    label: str
    power: str
    mana: int
    glyph: str
    style: str
    targeted: bool     # needs cursor x/y


POWERS: list[PowerDef] = [
    PowerDef("1", "Raise land",   sim.POWER_RAISE,
             sim.POWER_COST[sim.POWER_RAISE], "▲",
             "bold rgb(220,220,140) on rgb(30,30,10)", True),
    PowerDef("2", "Lower land",   sim.POWER_LOWER,
             sim.POWER_COST[sim.POWER_LOWER], "▼",
             "bold rgb(140,180,220) on rgb(10,18,30)", True),
    PowerDef("3", "Earthquake",   sim.POWER_EARTHQUAKE,
             sim.POWER_COST[sim.POWER_EARTHQUAKE], "⚡",
             "bold rgb(230,180,60) on rgb(40,28,5)", True),
    PowerDef("4", "Flood",        sim.POWER_FLOOD,
             sim.POWER_COST[sim.POWER_FLOOD], "≋",
             "bold rgb(120,180,230) on rgb(10,25,50)", False),
    PowerDef("5", "Swamp",        sim.POWER_SWAMP,
             sim.POWER_COST[sim.POWER_SWAMP], "☠",
             "bold rgb(150,120,60) on rgb(20,14,5)", True),
    PowerDef("6", "Knight",       sim.POWER_KNIGHT,
             sim.POWER_COST[sim.POWER_KNIGHT], "♞",
             "bold rgb(240,230,200) on rgb(30,28,20)", False),
    PowerDef("7", "Armageddon",   sim.POWER_ARMAGEDDON,
             sim.POWER_COST[sim.POWER_ARMAGEDDON], "☢",
             "bold rgb(250,120,80) on rgb(40,12,8)", False),
]


# ---- MapView ----------------------------------------------------------

class MapView(ScrollView):
    """Heightmap + unit overlay, with a divine cursor."""

    DEFAULT_CSS = "MapView { padding: 0; }"

    cursor_x: reactive[int] = reactive(0)
    cursor_y: reactive[int] = reactive(0)

    class TargetApply(Message):
        def __init__(self, x: int, y: int) -> None:
            self.x, self.y = x, y
            super().__init__()

    def __init__(self, s: sim.Sim) -> None:
        super().__init__()
        self.sim = s
        self.virtual_size = Size(s.W, s.H)
        self.cursor_x = s.scenario.player_start[0]
        self.cursor_y = s.scenario.player_start[1]

        # Pre-parse styles.
        self._height_styles: dict[str, Style] = {
            klass: Style.parse(tiles.style_for_height(klass))
            for klass in tiles.COLOR_HEIGHT
        }
        self._walker_styles: dict[int, Style] = {
            side: Style.parse(tiles.walker_style(side))
            for side in (sim.SIDE_PLAYER, sim.SIDE_AI, sim.SIDE_NEUTRAL)
        }
        self._hut_styles: dict[int, Style] = {
            side: Style.parse(tiles.hut_style(side))
            for side in (sim.SIDE_PLAYER, sim.SIDE_AI, sim.SIDE_NEUTRAL)
        }
        self._cursor_style = Style.parse("bold black on rgb(255,220,80)")
        self._cursor_dim = Style.parse("bold rgb(40,40,0) on rgb(200,170,40)")
        self._unknown = Style.parse("bold magenta on black")
        # Ownership overlay tints — subtle; shown on a toggle.
        self._owner_tint = {
            sim.SIDE_PLAYER: Style.parse("rgb(255,230,110) on rgb(25,22,6)"),
            sim.SIDE_AI:     Style.parse("rgb(230,100,110) on rgb(30,8,10)"),
        }

        self._anim_frame = 0
        self._last_map_serial = -1
        self.show_ownership: bool = False

    # --- animation ---
    def advance_animation(self) -> None:
        self._anim_frame ^= 1
        self.refresh()

    # --- render ---
    def render_line(self, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        tile_y = y + int(scroll_y)
        width = self.size.width
        s = self.sim
        if tile_y < 0 or tile_y >= s.H:
            return Strip.blank(width)

        start_x = max(0, int(scroll_x))
        end_x = min(s.W, start_x + width)

        # Fast lookups for overlays.
        walker_map: dict[tuple[int, int], sim.Walker] = {
            (w.x, w.y): w for w in s.walkers
        }
        hut_map: dict[tuple[int, int], sim.Hut] = {
            (h.x, h.y): h for h in s.huts
        }

        cx, cy = self.cursor_x, self.cursor_y
        cursor_now = (self._cursor_dim if self._anim_frame
                      else self._cursor_style)

        segments: list[Segment] = []
        run_chars: list[str] = []
        run_style: Style | None = None

        for x in range(start_x, end_x):
            h = s.height_at(x, tile_y)
            klass = "swamp" if s.swamp[tile_y * s.W + x] else tiles.height_class(h)

            glyph = tiles.glyph_for_height(klass, x, tile_y)
            # Water ripple animation — 2-frame swap for water classes.
            if klass in ("deep_water", "water") and self._anim_frame == 1:
                glyph = "≈" if klass == "deep_water" else "∼"

            style: Style = self._height_styles.get(klass, self._unknown)

            # Ownership overlay.
            if self.show_ownership:
                owner = s.owner[tile_y * s.W + x]
                tint = self._owner_tint.get(owner)
                if tint is not None:
                    style = tint

            # Hut on top.
            hut = hut_map.get((x, tile_y))
            if hut is not None:
                glyph = tiles.hut_glyph()
                style = self._hut_styles.get(hut.side, self._unknown)

            # Walker on top of hut (combat renders walker).
            walker = walker_map.get((x, tile_y))
            if walker is not None:
                glyph = tiles.walker_glyph(walker.state)
                style = self._walker_styles.get(walker.side, self._unknown)

            # Cursor wins.
            if x == cx and tile_y == cy:
                style = cursor_now

            if style is run_style:
                run_chars.append(glyph)
            else:
                if run_chars and run_style is not None:
                    segments.append(Segment("".join(run_chars), run_style))
                run_chars = [glyph]
                run_style = style
        if run_chars and run_style is not None:
            segments.append(Segment("".join(run_chars), run_style))

        visible = end_x - start_x
        if visible < width:
            segments.append(Segment(" " * (width - visible)))
        return Strip(segments, width)

    # --- refresh helpers ---
    def refresh_all_tiles(self) -> None:
        self._last_map_serial = self.sim.map_serial
        self.refresh()

    def refresh_if_map_changed(self) -> bool:
        serial = self.sim.map_serial
        if serial != self._last_map_serial:
            self._last_map_serial = serial
            self.refresh()
            return True
        return False

    def scroll_to_cursor(self) -> None:
        self.scroll_to_region(
            Region(self.cursor_x - 3, self.cursor_y - 2, 7, 5),
            animate=False, force=True,
        )

    def _refresh_row(self, tile_y: int) -> None:
        self.refresh(Region(0, tile_y, self.sim.W, 1))

    def watch_cursor_x(self, old: int, new: int) -> None:
        if not self.is_mounted:
            return
        self._refresh_row(self.cursor_y)
        self.scroll_to_cursor()

    def watch_cursor_y(self, old: int, new: int) -> None:
        if not self.is_mounted:
            return
        self._refresh_row(old)
        self._refresh_row(new)
        self.scroll_to_cursor()

    # --- mouse ---
    def _event_to_tile(self, event: events.MouseEvent) -> tuple[int, int] | None:
        tx = event.x + int(self.scroll_offset.x)
        ty = event.y + int(self.scroll_offset.y)
        if 0 <= tx < self.sim.W and 0 <= ty < self.sim.H:
            return (tx, ty)
        return None

    def on_mouse_down(self, event: events.MouseDown) -> None:
        spot = self._event_to_tile(event)
        if spot is None:
            return
        self.cursor_x, self.cursor_y = spot
        self.post_message(self.TargetApply(*spot))


# ---- Side panels ------------------------------------------------------

class StatusPanel(Static):
    """Global status — tick, mana, ownership stats."""

    def __init__(self, s: sim.Sim) -> None:
        super().__init__()
        self.sim = s
        self.border_title = "GOD STATUS"
        self._last: tuple | None = None

    def refresh_panel(self) -> None:
        s = self.sim
        snap = (s.tick_count,
                s.mana[sim.SIDE_PLAYER], s.mana[sim.SIDE_AI],
                s.owned_tiles(sim.SIDE_PLAYER),
                s.owned_tiles(sim.SIDE_AI))
        if snap == self._last:
            return
        self._last = snap
        t = Text()
        t.append(f"{s.scenario.name}\n", style="bold yellow")
        t.append(f"tick {s.tick_count:>5}\n\n", style="dim")
        t.append("Your mana   ", style="bold yellow")
        t.append(f"{s.mana[sim.SIDE_PLAYER]:>6}\n", style="bold")
        t.append("Enemy mana  ", style="bold red")
        t.append(f"{s.mana[sim.SIDE_AI]:>6}\n\n", style="bold")
        t.append("Your land   ", style="yellow")
        t.append(f"{s.owned_tiles(sim.SIDE_PLAYER):>6}\n")
        t.append("Enemy land  ", style="red")
        t.append(f"{s.owned_tiles(sim.SIDE_AI):>6}\n")
        self.update(t)


class TribePanel(Static):
    """Walker / hut counts per side."""

    def __init__(self, s: sim.Sim) -> None:
        super().__init__()
        self.sim = s
        self.border_title = "TRIBES"
        self._last: tuple | None = None

    def refresh_panel(self) -> None:
        s = self.sim
        snap = (s.walkers_for(sim.SIDE_PLAYER),
                s.walkers_for(sim.SIDE_AI),
                s.huts_for(sim.SIDE_PLAYER),
                s.huts_for(sim.SIDE_AI))
        if snap == self._last:
            return
        self._last = snap
        t = Text()
        t.append("            Walkers   Huts\n", style="dim")
        t.append("Your tribe  ", style="bold yellow")
        t.append(f"{s.walkers_for(sim.SIDE_PLAYER):>6}  ")
        t.append(f"{s.huts_for(sim.SIDE_PLAYER):>4}\n")
        t.append("Enemy       ", style="bold red")
        t.append(f"{s.walkers_for(sim.SIDE_AI):>6}  ")
        t.append(f"{s.huts_for(sim.SIDE_AI):>4}\n")
        self.update(t)


class PowersPanel(Static):
    """Clickable power list with cost / availability."""

    class Selected(Message):
        def __init__(self, index: int) -> None:
            self.index = index
            super().__init__()

    def __init__(self, s: sim.Sim) -> None:
        super().__init__()
        self.sim = s
        self.border_title = "DIVINE POWERS"
        self.selected: int = 0

    def on_click(self, event: events.Click) -> None:
        idx = event.y
        if 0 <= idx < len(POWERS):
            self.post_message(self.Selected(idx))

    def refresh_panel(self) -> None:
        mana = self.sim.mana.get(sim.SIDE_PLAYER, 0)
        t = Text()
        for i, p in enumerate(POWERS):
            affordable = mana >= p.mana
            prefix = "▶ " if i == self.selected else "  "
            base_style = "bold reverse" if i == self.selected else ""
            if not affordable:
                base_style = (base_style + " dim").strip()
            t.append(prefix + p.key + " ", style=base_style)
            t.append(p.glyph, style=p.style or None)
            t.append(f" {p.label:<14}", style=base_style)
            t.append(f" {p.mana:>3}\n",
                     style="dim" if affordable else "red dim")
        t.append("\n")
        t.append_text(Text.from_markup(
            "[dim]arrows target · enter apply[/]\n"
            "[dim]p pause  o ownership  ? help[/]"
        ))
        self.update(t)


# ---- App --------------------------------------------------------------

class PopulousApp(App):
    CSS_PATH = "tui.tcss"
    TITLE = "Populous — Terminal"

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("p", "toggle_pause", "Pause"),
        Binding("t", "tutorial", "Tutorial"),
        Binding("l", "legend", "Legend"),
        Binding("o", "toggle_ownership", "Ownership"),
        Binding("question_mark", "help", "Help"),
        Binding("enter", "apply_power", "Apply", priority=True),
        Binding("space", "apply_power", "Apply", show=False, priority=True),
        Binding("up",    "move_cursor(0,-1)", "↑", show=False, priority=True),
        Binding("down",  "move_cursor(0,1)",  "↓", show=False, priority=True),
        Binding("left",  "move_cursor(-1,0)", "←", show=False, priority=True),
        Binding("right", "move_cursor(1,0)",  "→", show=False, priority=True),
        *[Binding(p.key, f"select_power({i})", show=False)
          for i, p in enumerate(POWERS)],
    ]

    paused: reactive[bool] = reactive(False)

    def __init__(self, scenario: str = "standard",
                 seed: int | None = None) -> None:
        super().__init__()
        self.sim = sim.Sim(scenario=scenario, seed=seed)
        self.map_view = MapView(self.sim)
        self.status_panel = StatusPanel(self.sim)
        self.tribe_panel = TribePanel(self.sim)
        self.powers_panel = PowersPanel(self.sim)
        self.message_log = RichLog(
            id="log", highlight=False, markup=True,
            wrap=False, max_lines=500,
        )
        self.message_log.border_title = "DIVINE LOG"
        self.flash_bar = Static(" ", id="flash-bar")
        self._flash_timer = None
        self._game_over_shown = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Horizontal(id="body"):
            with Vertical(id="map-col"):
                yield self.map_view
                yield self.flash_bar
                yield self.message_log
            with Vertical(id="side"):
                yield self.status_panel
                yield self.tribe_panel
                yield self.powers_panel
        yield Footer()

    async def on_mount(self) -> None:
        self.map_view.border_title = (
            f"{self.sim.scenario.name}  —  {self.sim.W}×{self.sim.H}"
        )
        self.map_view.refresh_all_tiles()
        self.map_view.scroll_to_cursor()
        self.status_panel.refresh_panel()
        self.tribe_panel.refresh_panel()
        self.powers_panel.refresh_panel()
        self.log_msg("[bold yellow]You are a god.[/] Shape the land.")
        self.log_msg("Press [bold]t[/] for tutorial, [bold]?[/] for keys.")
        self._show_hover_info(self.map_view.cursor_x, self.map_view.cursor_y,
                              force=True)
        self.set_interval(0.1, self.tick)
        self.set_interval(1.0, self.redraw_map)
        self.set_interval(0.5, self.map_view.advance_animation)

    # --- lifecycle ---
    def tick(self) -> None:
        if self.paused:
            return
        self.sim.sim_tick()
        self.status_panel.refresh_panel()
        self.tribe_panel.refresh_panel()
        self.powers_panel.refresh_panel()
        self.update_header()
        # Drain log.
        while self.sim.log:
            self.log_msg(self.sim.log.pop(0))
        # Game-over modal once.
        if self.sim.winner is not None and not self._game_over_shown:
            self._game_over_shown = True
            self.paused = True
            self.push_screen(GameOverScreen(self.sim.winner))

    def redraw_map(self) -> None:
        self.map_view.refresh_if_map_changed()

    def update_header(self) -> None:
        s = self.sim
        paused = " · ⏸ PAUSED" if self.paused else ""
        self.sub_title = (
            f"tick {s.tick_count}  ·  mana {s.mana[sim.SIDE_PLAYER]}  "
            f"·  you {s.walkers_for(sim.SIDE_PLAYER)}w/{s.huts_for(sim.SIDE_PLAYER)}h"
            f"  ·  enemy {s.walkers_for(sim.SIDE_AI)}w/{s.huts_for(sim.SIDE_AI)}h"
            f"{paused}"
        )
        cx, cy = self.map_view.cursor_x, self.map_view.cursor_y
        h = s.height_at(cx, cy)
        klass = tiles.height_class(h)
        self.map_view.border_title = (
            f"{s.scenario.name}  ·  cursor ({cx},{cy}) h={h} [{klass}]"
        )

    # --- logging ---
    _LOG_ICONS = {
        "info": ("ℹ ", "cyan"),
        "good": ("✓ ", "green"),
        "warn": ("⚠ ", "yellow"),
        "bad":  ("✗ ", "red"),
    }

    def log_msg(self, msg: str, level: str = "info") -> None:
        icon, color = self._LOG_ICONS.get(level, self._LOG_ICONS["info"])
        stamp = f"[dim][t{self.sim.tick_count:>5}][/]"
        self.message_log.write(f"{stamp} [bold {color}]{icon}[/]{msg}")

    def flash_status(self, msg: str, seconds: float = 1.5) -> None:
        self.flash_bar.update(Text.from_markup(msg))
        if self._flash_timer is not None:
            self._flash_timer.stop()

        def _clear() -> None:
            self._flash_timer = None
            self._show_hover_info(self.map_view.cursor_x,
                                  self.map_view.cursor_y, force=True)
        self._flash_timer = self.set_timer(seconds, _clear)

    def _show_hover_info(self, x: int, y: int, force: bool = False) -> None:
        if not force and self._flash_timer is not None:
            return
        s = self.sim
        h = s.height_at(x, y)
        klass = tiles.height_class(h)
        w = s.walker_at(x, y)
        hut = s.hut_at(x, y)
        extra = ""
        if hut is not None:
            extra = f"  hut {sim.SIDE_NAME[hut.side]} cap={hut.capacity}"
        elif w is not None:
            extra = f"  walker {sim.SIDE_NAME[w.side]} hp={w.hp}"
        elif s.is_habitable(x, y):
            extra = "  habitable"
        self.flash_bar.update(Text.from_markup(
            f"[{tiles.style_for_height(klass)}] "
            f"{tiles.glyph_for_height(klass, x, y)} [/]  "
            f"({x},{y})  h={h} [bold]{klass}[/]{extra}"
        ))

    # --- actions ---
    def action_toggle_pause(self) -> None:
        self.paused = not self.paused
        self.flash_status("[yellow]⏸ paused[/]" if self.paused
                          else "[green]▶ resumed[/]")
        self.update_header()

    def action_toggle_ownership(self) -> None:
        self.map_view.show_ownership = not self.map_view.show_ownership
        self.map_view.refresh()
        self.flash_status(
            f"Ownership overlay: [bold]"
            f"{'on' if self.map_view.show_ownership else 'off'}[/]"
        )

    def action_move_cursor(self, dx: str, dy: str) -> None:
        cx = max(0, min(self.sim.W - 1, self.map_view.cursor_x + int(dx)))
        cy = max(0, min(self.sim.H - 1, self.map_view.cursor_y + int(dy)))
        self.map_view.cursor_x = cx
        self.map_view.cursor_y = cy
        self.update_header()
        self._show_hover_info(cx, cy)

    def action_select_power(self, idx: str) -> None:
        i = int(idx)
        if 0 <= i < len(POWERS):
            self.powers_panel.selected = i
            self.powers_panel.refresh_panel()
            self.flash_status(f"Power: [bold]{POWERS[i].label}[/]")

    def action_apply_power(self) -> None:
        if self.sim.winner is not None:
            return
        p = POWERS[self.powers_panel.selected]
        cx, cy = self.map_view.cursor_x, self.map_view.cursor_y
        result = self.sim.use_power(sim.SIDE_PLAYER, p.power, cx, cy)
        if result == sim.TOOLRESULT_OK:
            if p.targeted:
                self.flash_status(f"[green]✓ {p.label}[/] @ ({cx},{cy})")
            else:
                self.flash_status(f"[green]✓ {p.label}[/]")
        elif result == sim.TOOLRESULT_NO_MANA:
            self.flash_status(f"[red]✗ not enough mana[/] for {p.label}")
        elif result == sim.TOOLRESULT_OUT_OF_BOUNDS:
            self.flash_status("[red]✗ cursor out of bounds[/]")
        elif result == sim.TOOLRESULT_BLOCKED:
            self.flash_status(f"[red]✗ cannot {p.label.lower()} here[/]")
        else:
            self.flash_status(f"[red]✗ {p.label} failed[/]")
        # Drain any log produced by the power.
        while self.sim.log:
            self.log_msg(self.sim.log.pop(0))
        self.map_view.refresh_all_tiles()
        self.status_panel.refresh_panel()
        self.powers_panel.refresh_panel()
        self.update_header()

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_tutorial(self) -> None:
        self.push_screen(TutorialScreen())

    def action_legend(self) -> None:
        self.push_screen(LegendScreen())

    # --- message routing ---
    def on_powers_panel_selected(self, message: PowersPanel.Selected) -> None:
        self.action_select_power(str(message.index))

    def on_map_view_target_apply(self, message: MapView.TargetApply) -> None:
        self.action_apply_power()


def run(scenario: str = "standard", seed: int | None = None) -> None:
    app = PopulousApp(scenario=scenario, seed=seed)
    try:
        app.run()
    finally:
        import sys
        # Terminal mouse-tracking reset, same as julius-tui.
        sys.stdout.write(
            "\033[?1000l\033[?1002l\033[?1003l\033[?1006l\033[?1015l\033[?25h"
        )
        sys.stdout.flush()
