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

"""Edits that used to raise out of the game loop, found by fuzzing it."""
import contextlib
import io
import random

import pytest
from blessed import Terminal

import vimny.game as main
import vimny.render.colors as colors
from vimny.engine import tape as T
from vimny.engine.world import Entity
from vimny.sharing.replay import _headless


class _OutOfKeys(Exception):
    pass


def _session(slug, script, *, edit=False, prepare=None, draw=False):
    """Type `script` into a level as the admin and return its Dungeon.

    `draw` keeps the real renderer running (its output is discarded), for the
    faults that only show when a frame reads the room."""
    dungeon = main._build_dungeon(slug, 42)
    if prepare:
        prepare(dungeon.room)
    term = Terminal(force_styling=False)
    colors.init(term)
    keys = iter(T.to_keys(script, term, separators=False))

    def _inkey(*a, **k):
        for key in keys:
            return key
        raise _OutOfKeys

    term.inkey = _inkey
    real_render = main.render_all
    with _headless(main), contextlib.redirect_stdout(io.StringIO()):
        if draw:
            main.render_all = real_render
        with pytest.raises(_OutOfKeys):
            main.run_dungeon(term, slug, {'max_hp': 400}, 'admin',
                             _dungeon=dungeon, _start_edit=edit)
    return dungeon


def test_the_pathfinder_can_tear_a_shortened_arena():
    for seed in range(4):
        random.seed(seed)
        before = main._build_dungeon('warden_pathfinder', 42).room.rows
        d = _session('warden_pathfinder', ':2,9d\r' + 'hl' * 45)
        assert d.room.rows < before          # the arena really was cut


@pytest.mark.parametrize('op', ['yy', 'dd'])
def test_the_editor_takes_a_line_with_an_entity_on_a_letter(op):
    def stack(room):
        ru = next(ru for ru in room.char_runs if ru.kind != 'void')
        room.add_entity(Entity(kind='goblin', row=ru.row, col=ru.col))
        room.spawn_pos = (ru.row, ru.col)
    _session('first_cave', op, edit=True, prepare=stack)


def test_editor_undo_restores_the_line_count():
    start = main._build_dungeon('g_sanctum', 42).room
    d = _session('g_sanctum', 'dd:1t3\ru', edit=True, draw=True)
    assert d.room.rows == len(d.room.cells) == start.rows


def test_editor_undo_steps_back_over_one_ex_command_at_a_time():
    """`:t` belongs on the editor's own stack: one `u` takes back the `:t`
    and leaves the edit before it standing."""
    once = _session('g_sanctum', 'x', edit=True).room
    back = _session('g_sanctum', 'x:1t3\ru', edit=True).room
    assert back.cells == once.cells
    assert back.char_runs == once.char_runs


@pytest.mark.parametrize('slug', ['indentation_sanctum', 'sculpting_chambers',
                                  'hall_of_echoes', 'grandmasters_sanctum'])
def test_a_level_survives_losing_its_exit(slug):
    def drop_exit(room):
        room.exit_pos = None
    _session(slug, 'hlx', prepare=drop_exit)
