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

"""A creature is still itself after an undo, and after its neighbour walks off."""
import pytest
from blessed import Terminal
from blessed.keyboard import Keystroke

import vimny.game as main
import vimny.render.colors as colors
from vimny.engine.world import Entity
from vimny.sharing.replay import _headless


class _OutOfKeys(Exception):
    pass


def test_undo_does_not_spot_the_same_goblin_twice():
    """Undo puts back clones; the player has already met them."""
    dungeon = main._build_dungeon('first_cave', 42)
    room = dungeon.room
    r0, c0 = room.spawn_pos
    far = max(((r, c) for r in range(room.rows) for c in range(room.cols)
               if room.is_passable(r, c)),
              key=lambda p: abs(p[0] - r0) + abs(p[1] - c0))
    room.add_entity(Entity(kind='goblin', row=far[0], col=far[1]))
    room.fog_cells = set()

    term = Terminal(force_styling=False)
    colors.init(term)
    # the trailing empty reads are idle polls: they let the banner rotate
    keys = iter([Keystroke(ch) for ch in 'lxu'] + [Keystroke('')] * 200)

    def _inkey(*a, **k):
        for key in keys:
            return key
        raise _OutOfKeys

    term.inkey = _inkey
    banners = []
    with _headless(main):
        main.render_all = lambda t, d, p, b, msg='', **k: banners.append(msg)
        with pytest.raises(_OutOfKeys):
            main.run_dungeon(term, 'first_cave', {}, 'admin', _dungeon=dungeon)
    after = banners[next(i for i, b in enumerate(banners) if 'undone' in b):]
    assert any('spotted' in b for b in banners)
    assert not any('spotted' in b for b in after)


def test_moving_off_a_shared_cell_leaves_the_other_entity_findable():
    room = main._build_dungeon('first_cave', 42).room
    elf  = Entity(kind='elf', row=1, col=1)
    coin = Entity(kind='gold', row=1, col=1)
    room.add_entity(elf)
    room.add_entity(coin)                  # the coin holds the cell's index slot
    room.move_entity(elf, 1, 2)
    assert room.entity_at(1, 1) is coin
    assert room.entity_at(1, 2) is elf
