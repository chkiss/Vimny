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

"""Frames cost bytes and time: say a style once per run, and do not draw one
frame per replayed macro key."""
import contextlib
import io
import re

import pytest
from blessed import Terminal
from blessed.keyboard import Keystroke

import vimny.game as main
from vimny.engine.budget import Budget
from vimny.engine.player import Player
from vimny.render import colors
from vimny.render.renderer import render_all
from vimny.sharing.replay import _headless

_SGR = re.compile(r'\x1b\[[0-9;]*m|\x1b\(B|\x0f')


@pytest.fixture
def styled(monkeypatch):
    """A truecolor terminal, with the palette handed back afterwards."""
    before = colors._term
    monkeypatch.setattr(Terminal, 'height', property(lambda self: 40))
    monkeypatch.setattr(Terminal, 'width', property(lambda self: 100))
    term = Terminal(kind='xterm-256color', force_styling=True)
    term.number_of_colors = 1 << 24
    colors.init(term)
    yield term
    colors.init(before)


def _painted(text, rst):
    """What the terminal ends up showing: every glyph with the style on it."""
    out, style, i = [], '', 0
    while i < len(text):
        if rst and text.startswith(rst, i):
            style, i = '', i + len(rst)
            continue
        m = _SGR.match(text, i)
        if m:
            style, i = style + m.group(), m.end()
            continue
        out.append((text[i], style))
        i += 1
    return out


def _frame(term, slug):
    d = main._build_dungeon(slug, 42)
    p = Player(row=d.room.spawn_pos[0], col=d.room.spawn_pos[1])
    p.wrap = True                            # only a wrap buffer (the Library) folds
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        render_all(term, d, p, Budget(20))
    return buf.getvalue()


@pytest.mark.parametrize('slug', ['gauntlet', 'rune_halls', 'archivists_library'])
def test_joined_cells_paint_the_same_picture_in_fewer_bytes(styled, monkeypatch, slug):
    import vimny.render.renderer as renderer
    monkeypatch.setattr(renderer.time, 'time', lambda: 1000.0)   # hold the animations
    joined = _frame(styled, slug)
    monkeypatch.setattr(colors, 'join_cells', ''.join)           # one style per cell
    plain = _frame(styled, slug)
    rst = colors.normal_fg()
    assert _painted(joined, rst) == _painted(plain, rst)
    # The Library is one line of prose in many colours: smaller, but not by half.
    assert len(joined) < len(plain) * (1 if slug == 'archivists_library' else 0.5)


def test_a_cell_of_another_shape_goes_through_whole(styled):
    rst = colors.normal_fg()
    odd = colors.floor_bg() + 'a' + colors.boss_fg() + 'b' + rst
    cell = colors.floor_bg() + 'x' + rst
    got = colors.join_cells([cell, odd, cell])
    assert _painted(got, rst) == _painted(cell + odd + cell, rst)


class _OutOfKeys(Exception):
    pass


def _frames(keys, slug='counting_crypts', prepare=None, monkeypatch=None):
    """Drive the loop; return [(player position, keys read)] per drawn frame."""
    dungeon = main._build_dungeon(slug, 42)
    if prepare:
        prepare(dungeon.room)
    term = Terminal(force_styling=False)
    colors.init(term)
    it = iter(keys)

    def _inkey(*a, **k):
        for key in it:
            return key
        raise _OutOfKeys

    term.inkey = _inkey
    frames, live = [], {}

    def _draw(t, d, player, b, msg='', **k):
        live['player'] = player
        frames.append((player.row, player.col))

    with _headless(main):
        main.render_all = _draw
        with pytest.raises(_OutOfKeys):
            main.run_dungeon(term, slug, {}, 'admin', _dungeon=dungeon)
    return frames, (live['player'].row, live['player'].col)


def test_a_long_macro_draws_few_frames_and_always_the_last(monkeypatch):
    clock = [0.0]

    def _tick():
        clock[0] += 0.001                   # 1 ms of game time per look
        return clock[0]

    monkeypatch.setattr(main.time, 'monotonic', _tick)
    keys = [Keystroke(ch) for ch in 'qallhq200@a']
    frames, final = _frames(keys)
    assert len(frames) < 60                 # 600 replayed keys
    assert frames[-1] == final


def test_a_wrap_buffer_draws_every_macro_key(monkeypatch):
    """Drawing measures the fold width gj/gk move by, so no frame may be skipped."""
    monkeypatch.setattr(main.time, 'monotonic', lambda: 0.0)
    keys = [Keystroke(ch) for ch in 'qallhq20@a']
    frames, _ = _frames(keys, slug='archivists_library')
    assert len(frames) > 60


def test_standing_on_an_entity_redraws_on_the_blink_not_every_poll(monkeypatch):
    phase = [False]
    monkeypatch.setattr(main, '_blink_on', lambda: phase[0])

    def polls():
        yield Keystroke('l')
        for i in range(200):
            phase[0] = i >= 100             # one flip in 200 idle polls
            yield Keystroke('')

    def under_foot(room):
        from vimny.engine.world import Entity
        r, c = room.spawn_pos
        room.add_entity(Entity(kind='entry_marker', row=r, col=c + 1))

    with_entity, _ = _frames(polls(), prepare=under_foot)
    phase[0] = False
    without, _ = _frames(polls())
    assert len(with_entity) == len(without) + 1
