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

"""One rule for undo, in play and in the editor: every change can be taken
back, and a command that changes nothing leaves the history as it was."""
import re
from pathlib import Path

import pytest
from blessed import Terminal
from blessed.keyboard import Keystroke

import vimny.game as main
import vimny.render.colors as colors
from vimny.engine.history import History
from vimny.engine.tape import to_keys
from vimny.engine.world import CellType, CharRun, Dungeon, Room, RoomType
from vimny.sharing.replay import _headless


# ── the object ────────────────────────────────────────────────────────────────

def test_a_new_change_ends_the_redo_branch():
    h = History()
    h.redo.append('later')
    h.push('before')
    assert (h.undo, h.redo) == (['before'], [])


def test_a_change_that_did_not_happen_leaves_no_trace():
    h = History()
    h.push('one')
    h.redo.append('later')
    h.push('two')
    h.drop()
    assert (h.undo, h.redo) == (['one'], ['later'])


# ── the game ──────────────────────────────────────────────────────────────────

class _OutOfKeys(Exception):
    pass


def _drive(tape: str, edit: bool) -> tuple:
    """Type `tape` in a small room holding 'alpha beta' over 'gamma'.
    Returns (text of each floor row, the live player)."""
    rows, cols = 5, 24
    cells = [[CellType.FLOOR if 0 < r < rows - 1 and 0 < c < cols - 1 else CellType.WALL
              for c in range(cols)] for r in range(rows)]
    room = Room(room_type=RoomType.ENTRY, rows=rows, cols=cols, cells=cells,
                spawn_pos=(1, 2), exit_pos=(3, cols - 2))
    room.budget = 500
    for r, text in ((1, 'alpha beta'), (2, 'gamma')):
        room.add_char_run(CharRun(r, 2, tuple(text), 'ancient'))
    room.rebuild_indexes()
    dungeon = Dungeon(name='undo', seed=1)
    dungeon.rooms, dungeon.current_room = [room], 0

    term = Terminal(force_styling=False)
    colors.init(term)
    # Tape notation has no <C-r>: redo is not a key a solution ever presses.
    keys = iter([Keystroke('\x12') if key is None else key
                 for part in re.split('(<C-r>)', tape)
                 for key in ([None] if part == '<C-r>' else to_keys(part, term))])

    def inkey(*a, **k):
        for key in keys:
            return key
        raise _OutOfKeys

    term.inkey = inkey
    live = {}
    with _headless(main):
        main.render_all = lambda t, d, p, *a, **k: live.update(room=d.room, player=p)
        with pytest.raises(_OutOfKeys):
            main.run_dungeon(term, 'custom', {}, 'admin', _dungeon=dungeon, _start_edit=edit)
    out = []
    for r in range(1, rows - 1):
        line = [' '] * cols
        for run in live['room'].char_runs:
            if run.row == r:
                line[run.col:run.col + len(run.symbols)] = run.symbols
        out.append(''.join(line).strip())
    return out, live['player']


_START = ['alpha beta', 'gamma', '']

_CHANGES = ['x', '3x', 'dw', 'dd', 'D', 'rZ', '~', '>>', 'gUw', 'vlld', 'Vd', 'vllrZ', 'VU',
            '<C-v>jd', 'vjJ', 'ylp', 'RZZ<Esc>', ':s/a/Z/<CR>']


@pytest.mark.parametrize('edit', [False, True], ids=['play', 'editor'])
@pytest.mark.parametrize('change', _CHANGES)
def test_u_takes_back_any_change_and_redo_brings_it_again(change, edit):
    changed, _ = _drive(change, edit)
    if changed == _START:
        pytest.skip('this command does nothing in this mode')
    assert _drive(change + 'u', edit)[0] == _START
    assert _drive(change + 'u<C-r>', edit)[0] == changed


@pytest.mark.parametrize('edit', [False, True], ids=['play', 'editor'])
@pytest.mark.parametrize('nothing', ['yw', 'yy'])
def test_a_yank_keeps_redo(nothing, edit):
    changed, _ = _drive('x', edit)
    assert _drive('xu' + nothing + '<C-r>', edit)[0] == changed


def test_a_visual_yank_in_the_editor_is_not_a_change():
    changed, _ = _drive('x', True)
    assert _drive('xu' + 'vly' + '<C-r>', True)[0] == changed
    assert _drive('xvlyu', True)[0] == _START


def test_typing_in_the_editor_ends_the_redo_branch():
    typed = _drive('xuiQ<Esc>', True)[0]
    assert typed != _START
    assert _drive('xuiQ<Esc><C-r>', True)[0] == typed


def test_only_checkpoint_chooses_a_history():
    """A command that picks its own stack is how `u` once missed forge edits."""
    src = Path(main.__file__).read_text(encoding='utf-8')
    assert not re.findall(r'\b(?:undo_stack|redo_stack|ed_undo|ed_redo)\b', src)
    assert not re.findall(r'ed_past\.push|\.undo\.append|\.redo\.append', src)
