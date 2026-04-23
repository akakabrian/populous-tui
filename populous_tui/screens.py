"""Modal screens — Help, Tutorial, Legend, GameOver."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from . import sim


_HELP_TEXT = """[bold yellow]Populous TUI — Keybindings[/]

[bold]Movement[/]
  arrows      move divine cursor
  enter       apply current power at cursor
  space       same as enter

[bold]Powers (number keys)[/]
  1           raise land (1 mana)
  2           lower land (1 mana)
  3           earthquake (50 mana, targeted)
  4           flood (80 mana, global)
  5           swamp (40 mana, targeted)
  6           summon knight (120 mana)
  7           armageddon (250 mana)

[bold]Game[/]
  p           pause / resume
  t           tutorial
  l           legend
  ?           this help
  q           quit

Press [bold]escape[/] to close this dialog.
"""

_TUTORIAL_TEXT = """[bold yellow]Tutorial — Shape the Land[/]

You are a god. Your tribe is the [yellow]yellow[/] walkers.
The enemy tribe is [red]red[/]. Use divine powers to help yours
and smite theirs.

1. [bold]Walkers wander[/] across habitable land. When a walker
   finds a flat plot, it builds a [bold]hut[/] (⌂). Huts spawn
   more walkers.

2. [bold]Flatten land[/] for your walkers with [bold]1[/] (raise)
   and [bold]2[/] (lower). Every tile edit costs 1 mana. Habitable
   land must be flat-ish — no cliffs between a tile and its
   neighbours.

3. [bold]Lowering land to water[/] drowns walkers standing on it.
   A classic way to smite an enemy settlement: lower the ground
   beneath their huts.

4. [bold]Mana comes from owned land[/]. The more habitable tiles
   closer to your huts than to the enemy's, the faster you gain
   mana. Expand.

5. [bold]Divine powers[/] are the late game. Flood drops the whole
   map by 1 height — devastating to coastal enemies, safe for
   your inland huts.

6. [bold]Victory[/] is achieved when the enemy has no walkers and
   no huts. Convert or annihilate — your choice.

Press [bold]escape[/] to close.
"""

_LEGEND_TEXT = """[bold yellow]Map Legend[/]

[bold]Terrain heights[/]
  [rgb(40,70,140)]~ ≈[/]  deep water       [rgb(220,200,130)]. ,[/]  sand / coast
  [rgb(70,130,200)]∼ ·[/]  shallow water    [bold rgb(110,180,70)]" '[/]  grass (habitable)
  [bold rgb(80,140,50)]^ ∧[/]  hills             [rgb(140,130,120)]▲ △[/]  rock
  [bold rgb(240,240,250)]▓ █[/]  snow              [rgb(90,70,40)]░ ▒[/]  swamp

[bold]Units[/]
  [bold rgb(255,230,110)]☺[/]   your walker        [bold rgb(255,230,110)]⌂[/]  your hut
  [bold rgb(230,100,110)]☺[/]   enemy walker       [bold rgb(230,100,110)]⌂[/]  enemy hut
  [bold rgb(255,230,110)]♞[/]   your knight

[bold]Cursor[/]
  [bold black on rgb(255,220,80)] ? [/]  your divine target

Press [bold]escape[/] to close.
"""


class _ModalText(ModalScreen):
    """Common base — shows a single Static text block, closes on escape."""

    BINDINGS = [("escape", "app.pop_screen", "Close")]

    def __init__(self, text: str) -> None:
        super().__init__()
        self._text = text

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self._text, id="body")


class HelpScreen(_ModalText):
    def __init__(self) -> None:
        super().__init__(_HELP_TEXT)


class TutorialScreen(_ModalText):
    def __init__(self) -> None:
        super().__init__(_TUTORIAL_TEXT)


class LegendScreen(_ModalText):
    def __init__(self) -> None:
        super().__init__(_LEGEND_TEXT)


class GameOverScreen(ModalScreen):
    """Shown when sim.winner is set. Press q to quit or n for new game."""

    BINDINGS = [
        ("escape", "app.pop_screen", "Close"),
        ("q", "app.quit", "Quit"),
    ]

    def __init__(self, winner: int) -> None:
        super().__init__()
        self.winner = winner

    def compose(self) -> ComposeResult:
        if self.winner == sim.SIDE_PLAYER:
            title = "[bold yellow]VICTORY[/]"
            body = "The enemy tribe is no more.\nYour people build temples\nin your name."
        elif self.winner == sim.SIDE_AI:
            title = "[bold red]DEFEAT[/]"
            body = "Your tribe is wiped out.\nThe enemy god laughs.\nPress q to quit."
        else:
            title = "[bold]DRAW[/]"
            body = "Both tribes perished.\nThe land is silent.\nPress q to quit."
        with Vertical():
            yield Static(f"\n  {title}\n\n  {body}\n\n  [dim]escape to dismiss · q to quit[/]",
                         id="body")
