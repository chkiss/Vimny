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

"""Sending only the rows that changed must leave the screen exactly as sending
every row would. A small terminal emulator reads both streams and compares."""
import ast
import contextlib
import io
import re
from pathlib import Path

import pytest
from blessed import Terminal

import vimny.game as main
import vimny.render.screen as SCREEN
from vimny.engine.tape import to_keys
from vimny.render import colors

ROWS, COLS = 45, 100
_CSI = re.compile(r'\x1b\[([0-9;?]*)([A-Za-z])|\x1b\(B|\x0f')


class Emulator:
    """Cells, and the style each was painted in. Exactly what Vimny emits."""

    def __init__(self):
        self.cells = {}
        self.r = self.c = 0
        self.fg = self.bg = None
        self.attrs = frozenset()

    def feed(self, text):
        i = 0
        while i < len(text):
            m = _CSI.match(text, i)
            if m:
                i = m.end()
                self._control(m)
                continue
            ch, i = text[i], i + 1
            if ch == '\n':
                self.r, self.c = self.r + 1, 0
                assert self.r < ROWS, 'the frame scrolled the screen'
            else:
                assert ch >= ' ', repr(ch)
                self.cells[self.r, self.c] = (ch, self.fg, self.bg, self.attrs)
                self.c += 1

    def _control(self, m):
        args, final = m.group(1), m.group(2)
        if final == 'H':
            nums = [int(n) for n in args.split(';')] if args else [1, 1]
            self.r, self.c = nums[0] - 1, nums[1] - 1
        elif final == 'J':
            self.cells.clear()
        elif final == 'm':
            nums = [int(n) for n in args.split(';')] if args else [0]
            while nums:
                n = nums.pop(0)
                if n == 0:
                    self.fg = self.bg = None
                    self.attrs = frozenset()
                elif n in (38, 48):
                    colour, nums = tuple(nums[:4]), nums[4:]
                    if n == 38:
                        self.fg = colour
                    else:
                        self.bg = colour
                elif n == 39:
                    self.fg = None
                elif n == 49:
                    self.bg = None
                else:
                    self.attrs |= {n}


@pytest.fixture
def term(monkeypatch):
    before = colors._term
    monkeypatch.setattr(Terminal, 'height', property(lambda self: ROWS))
    monkeypatch.setattr(Terminal, 'width', property(lambda self: COLS))
    t = Terminal(kind='xterm-256color', force_styling=True)
    t.number_of_colors = 1 << 24
    colors.init(t)
    yield t
    colors.init(before)
    SCREEN.forget()


class _OutOfKeys(Exception):
    pass


def _play(term, monkeypatch, slug, tape, mirror=None, player_name='admin'):
    """Drive the live loop with diffing on. Returns the bytes sent per key read.

    With `mirror`, every frame is also fed whole to a second emulator, and the
    two screens are compared each time the game asks for a key.
    """
    dungeon = main._build_dungeon(slug, 42)
    sent = io.StringIO()
    seen, sizes = [0], []
    real, whole = Emulator(), Emulator()

    if mirror:
        paint, put = SCREEN.paint, SCREEN.put
        monkeypatch.setattr(SCREEN, 'paint', lambda t, lines: (
            whole.feed(t.home + '\n'.join(lines)), paint(t, lines))[1])
        monkeypatch.setattr(SCREEN, 'put', lambda text: (
            whole.feed(text), put(text))[1])

    keys = iter(to_keys(tape, term))

    def inkey(*a, **k):
        text = sent.getvalue()[seen[0]:]
        seen[0] += len(text)
        sizes.append(len(text.encode()))
        if mirror:
            real.feed(text)
            assert real.cells == whole.cells, f'screens differ after {len(sizes)} keys'
        for key in keys:
            return key
        raise _OutOfKeys

    term.inkey = inkey
    monkeypatch.setattr(main.time, 'sleep', lambda *a: None)
    with contextlib.redirect_stdout(sent), SCREEN.session():
        with contextlib.suppress(_OutOfKeys):
            main.run_dungeon(term, slug, {}, player_name, _dungeon=dungeon)
    return sizes


_WANDER = ('lllhjjkk3l$0wbe' 'vll<Esc>Vj<Esc>' '/a<CR>nN' ':set number<CR>'
           'xu' 'ihi<Esc>' ':nonsense<CR>' 'qalq@a' 'G' 'gg' 'dd' 'u' 'jjjj')


@pytest.mark.parametrize('slug', [
    'first_cave', 'counting_crypts', 'gauntlet', 'screen_vault', 'hall_of_echoes',
    'archivists_library', 'warden_pathfinder', 'warden_eternal', 'waypoint_sanctum'])
def test_the_patched_screen_is_the_whole_frame(term, monkeypatch, slug):
    sizes = _play(term, monkeypatch, slug, _WANDER, mirror=True)
    assert len(sizes) > 40


def test_a_step_sends_a_fraction_of_a_frame(term, monkeypatch):
    monkeypatch.setattr(SCREEN, '_HEAL_SECS', 1e9)
    sizes = _play(term, monkeypatch, 'counting_crypts', 'lh' * 20)
    steps = sorted(sizes[2:])
    assert sizes[0] > 5000                       # the first frame is whole
    assert steps[len(steps) // 2] < sizes[0] / 4


def _paint(term, lines):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        SCREEN.paint(term, lines)
    return buf.getvalue()


def test_frames_are_whole_outside_a_session(term):
    assert _paint(term, ['a', 'b']) == _paint(term, ['a', 'b']) == term.home + 'a\nb'


@pytest.mark.parametrize('damage', ['put', 'resize', 'rows', 'time'])
def test_a_frame_is_whole_when_the_screen_is_in_doubt(term, monkeypatch, damage):
    clock = [100.0]
    monkeypatch.setattr(SCREEN.time, 'monotonic', lambda: clock[0])
    with SCREEN.session():
        assert _paint(term, ['a', 'b']) == term.home + 'a\nb'
        assert _paint(term, ['a', 'c']) == term.move_yx(1, 0) + 'c'
        assert _paint(term, ['a', 'c']) == ''
        lines = ['a', 'c']
        if damage == 'put':
            with contextlib.redirect_stdout(io.StringIO()):
                SCREEN.put('*')
        elif damage == 'resize':
            monkeypatch.setattr(Terminal, 'width', property(lambda self: COLS + 1))
        elif damage == 'rows':
            lines = ['a', 'c', 'd']
        else:
            clock[0] += SCREEN._HEAL_SECS
        assert _paint(term, lines) == term.home + '\n'.join(lines)


def test_a_frame_taller_than_the_window_is_never_patched(term):
    tall = ['x'] * (ROWS + 1)
    with SCREEN.session():
        assert _paint(term, tall) == _paint(term, tall) == term.home + '\n'.join(tall)


def test_moving_the_cursor_does_not_cost_a_frame(term):
    with SCREEN.session():
        _paint(term, ['a'])
        with contextlib.redirect_stdout(io.StringIO()):
            SCREEN.cursor(term.move_yx(0, 0))
        assert _paint(term, ['a']) == ''


def test_nothing_else_in_the_game_prints():
    """A stray print paints over a frame `paint` believes is still there."""
    root = Path(main.__file__).parent
    files = [root / 'game.py', root / 'forge.py', *(root / 'engine').glob('*.py'),
             *(p for p in (root / 'render').glob('*.py') if p.name != 'screen.py')]
    stray = [f'{p.name}:{n.lineno}' for p in files
             for n in ast.walk(ast.parse(p.read_text(encoding='utf-8')))
             if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == 'print']
    assert stray == []
