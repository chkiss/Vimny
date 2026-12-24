# Vimny — a Vim-teaching dungeon crawler.
# Copyright (C) 2026 Chas Kissick
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The one way out to the terminal.

A step changes about two rows of forty-five, so `paint` sends only the rows
that differ from the frame already on screen. That is only sound if it KNOWS
what is on screen, which is why everything else the game draws (popups,
sparks, falling water, cursor switches) goes through `put`: it writes, and
forgets the frame, so the next `paint` is whole.

Row-diffing is off until `session()` turns it on. A caller outside a live game
(a test, the replayer, a tool) gets every frame whole.
"""
import time
from contextlib import contextmanager

# Something that is not Vimny can still scribble on the screen: a background
# job, a `wall`, a resize that ends where it began. A whole frame now and then
# means the damage never outlives a few seconds of play.
_HEAL_SECS = 5.0

_live  = False
_shown = None          # (height, width, rows) on screen, or None for "unknown"
_whole_at = 0.0        # when the last whole frame went out


def forget() -> None:
    """The screen no longer holds the last frame; paint the next one whole."""
    global _shown
    _shown = None


@contextmanager
def session():
    """Diff frames for the length of a live game."""
    global _live
    was, _live = _live, True
    forget()
    try:
        yield
    finally:
        _live = was
        forget()


def put(text: str) -> None:
    """Write anything that is not a whole frame."""
    forget()
    print(text, end='', flush=True)


def cursor(text: str) -> None:
    """Move, show or hide the cursor. No cell changes, so the frame stands."""
    print(text, end='', flush=True)


def paint(term, lines: list) -> None:
    """Show a frame: one string per screen row, from the top left."""
    global _shown, _whole_at
    frame = '\n'.join(lines)
    if not _live:
        print(term.home + frame, end='', flush=True)
        return
    rows = frame.split('\n')
    size = (term.height, term.width)
    now  = time.monotonic()
    # A frame taller than the window scrolls it, and then no row is where its
    # number says. A terminal that cannot place the cursor cannot be patched.
    fits = len(rows) <= size[0] and bool(term.move_yx(0, 0))
    if (not fits or _shown is None or _shown[0] != size
            or len(_shown[1]) != len(rows) or now - _whole_at >= _HEAL_SECS):
        print(term.home + frame, end='', flush=True)
        _shown, _whole_at = ((size, rows) if fits else None), now
        return
    out = ''.join(term.move_yx(i, 0) + new
                  for i, (new, old) in enumerate(zip(rows, _shown[1])) if new != old)
    if out:
        print(out, end='', flush=True)
    _shown = (size, rows)
