"""Glyph / colour lookup for heights, huts, walkers.

Height classes (derived from 0..MAX_HEIGHT):
  deep_water  (h <= 0)
  water       (h == 1)
  sand        (h == 2)           — habitable low (coast)
  grass       (h in [3, 4])      — habitable mid
  hill        (h in [5, 6])      — habitable high
  rock        (h == 7)
  snow        (h >= 8)

Walkers and huts are drawn on top of their height tile. Cursor beats
everything.
"""

from __future__ import annotations

from . import sim


def height_class(h: int) -> str:
    if h <= 0:
        return "deep_water"
    if h == 1:
        return "water"
    if h == 2:
        return "sand"
    if h in (3, 4):
        return "grass"
    if h in (5, 6):
        return "hill"
    if h == 7:
        return "rock"
    return "snow"


# 2-glyph pattern per class; render_line picks pattern[(x+y)&1].
_PATTERN: dict[str, tuple[str, str]] = {
    "deep_water":   ("~", "≈"),
    "water":        ("∼", "·"),
    "sand":         (".", ","),
    "grass":        ('"', "'"),
    "hill":         ("^", "∧"),
    "rock":         ("▲", "△"),
    "snow":         ("▓", "█"),
    "swamp":        ("░", "▒"),
}


def glyph_for_height(klass: str, x: int, y: int) -> str:
    p = _PATTERN.get(klass, ("?", "?"))
    return p[(x + y) & 1]


# Foreground colour per height class.
COLOR_HEIGHT: dict[str, str] = {
    "deep_water": "rgb(40,70,140)",
    "water":      "rgb(70,130,200)",
    "sand":       "rgb(220,200,130)",
    "grass":      "bold rgb(110,180,70)",
    "hill":       "bold rgb(80,140,50)",
    "rock":       "rgb(140,130,120)",
    "snow":       "bold rgb(240,240,250)",
    "swamp":      "rgb(90,70,40)",
}

# Background — darker tint of same family.
BG_HEIGHT: dict[str, str] = {
    "deep_water": "rgb(4,12,32)",
    "water":      "rgb(8,22,48)",
    "sand":       "rgb(40,32,15)",
    "grass":      "rgb(18,40,14)",
    "hill":       "rgb(22,38,14)",
    "rock":       "rgb(30,26,22)",
    "snow":       "rgb(60,70,85)",
    "swamp":      "rgb(25,18,10)",
}


def style_for_height(klass: str) -> str:
    return f"{COLOR_HEIGHT.get(klass, 'magenta')} on {BG_HEIGHT.get(klass, 'black')}"


# ---- Walker / hut glyphs ----------------------------------------------

# Walkers: 'w' for regular, 'K' for knight. Colour by side.
# Huts: '⌂' glyph.

SIDE_FG = {
    sim.SIDE_PLAYER: "rgb(255,230,110)",    # warm yellow — "the sun tribe"
    sim.SIDE_AI:     "rgb(230,100,110)",    # red — "the cursed tribe"
    sim.SIDE_NEUTRAL: "rgb(160,160,160)",
}

SIDE_BG_TINT = {
    sim.SIDE_PLAYER: "rgb(40,30,10)",
    sim.SIDE_AI:     "rgb(40,10,12)",
    sim.SIDE_NEUTRAL: "rgb(10,10,10)",
}


def walker_glyph(state: int) -> str:
    if state == sim.WALKER_KNIGHT:
        return "♞"
    return "☺"


def hut_glyph() -> str:
    return "⌂"


def walker_style(side: int) -> str:
    return f"bold {SIDE_FG[side]} on {SIDE_BG_TINT[side]}"


def hut_style(side: int) -> str:
    return f"bold {SIDE_FG[side]} on {SIDE_BG_TINT[side]}"
