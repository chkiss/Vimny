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

"""The Refrain Vault (42) — repeats + remote yank, sung to London Bridge.

The falling verses were written "falling up"; the build and key verses keep
"up" rightly, so :%s/up/down/g wrecks them and no contiguous range spans
both falling verses while sparing the middle. "my fair lady." exists ONLY
as the torn line across the water: :1j + :1y once, then p at each verse
end (yank once, lay it four times). Canonical: ranged :13,15s/up/down/g,
:4,6&& while /g is fresh, join, yank, the paste tour. Par 41."""
import math
import pytest
from blessed.keyboard import Keystroke
from blessed import Terminal

import vimny.game as main
from vimny.engine.world import CellType
from vimny.engine import substitute as S
from vimny.generation.dungeon_gen import (
    build_dungeon_refrain_vault,
    _RV_ROWS, _RV_COLS, _RV_BAND, _RV_WTR, _RV_SONG, _RV_CORRUPT,
    _RV_SEAL_ROW, _RV_SEAL_COL, _RV_EXIT_COL, _RV_TRUE, _RV_PAR, _RV_BUDGET,
    _RV_CTX,
)
from tests import SEEDS, cached_room
from vimny.engine.tape import to_keys

ENTER = Keystroke('\r', code=343, name='KEY_ENTER')


def _room(seed=0):
    return cached_room('build_dungeon_refrain_vault', seed)


def _fresh(seed=0):
    return build_dungeon_refrain_vault(seed)


def _K(s):
    """Keystroke string → keys. `to_keys` is the ONE converter: tokens like
    `<CR>` and `<Space>` are several glyphs but one keystroke, so they can
    only be matched whole (vimny/engine/tape.py). `separators=False`: this is a
    hand-written keystroke string, not a tape, so a space in it is a space the
    player types (`:6s/^  //`), never display spacing."""
    return to_keys(s, separators=False)


def _tape_keys(answer):
    keys = []
    for tok in answer.split(' '):
        keys += _K(tok)
    return keys


def _drive(dungeon, keys, monkeypatch, finish=':wq\r', player_name='Scribe'):
    keys = list(keys) + _K(finish)
    monkeypatch.setattr(main, 'render_all', lambda *a, **k: None)
    monkeypatch.setattr(main.time, 'sleep', lambda *a, **k: None)
    for anim in ('_fireworks_animation', '_win_animation', '_starfield_victory',
                 '_heart_container_animation', '_unlock_animation',
                 '_void_fall_animation', '_drown_animation'):
        monkeypatch.setattr(main, anim, lambda *a, **k: None)
    monkeypatch.setattr(main, '_show_catalog_scroll', lambda *a, **k: None)
    monkeypatch.setattr(main, '_show_scroll_by_id', lambda *a, **k: None)
    monkeypatch.setattr(Terminal, 'height', property(lambda self: 45))
    term = Terminal()
    it = iter(keys)
    monkeypatch.setattr(term, 'inkey', lambda *a, **k: next(it, Keystroke('')))
    return main.run_dungeon(term, 'refrain_vault', {}, player_name=player_name,
                            _dungeon=dungeon)


# ── structure ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("seed", SEEDS)
def test_the_song_stands_written_wrong(seed):
    r = _room(seed)
    assert (r.rows, r.cols) == (_RV_ROWS, _RV_COLS)
    assert r.cells[_RV_SEAL_ROW][_RV_SEAL_COL] == CellType.WALL
    assert r.par == _RV_PAR and r.budget == math.ceil(_RV_PAR * 1.4)
    carved = [t for t in _RV_TRUE if t != 'my fair lady.']
    for i, true_line in enumerate(carved):
        row = _RV_SONG[0] + i
        full = S.line_text(r, row)[0]
        assert full == full.lstrip()               # left-aligned, flush at lo
        writ = full.rstrip()
        if row in _RV_CORRUPT:
            assert writ == true_line.replace('down', 'up')
            kinds = {ru.kind for ru in r._char_runs_by_row[row]}
            assert kinds == {'ember'}
        else:
            assert writ == true_line
            assert {ru.kind for ru in r._char_runs_by_row[row]} == {'verdant'}
    # the torn refrain waits in the chasm — the ONLY copy anywhere: no
    # song-side "my fair lady." to yank instead
    assert S.line_text(r, 1)[0].strip() == 'my fair'
    assert S.line_text(r, 2)[0].strip() == 'lady.'
    for row in range(_RV_SONG[0], r.rows):
        assert 'lady' not in S.line_text(r, row)[0]
    # "up" is TRUE in the build and key verses (the :%s trap)
    for row in (7, 9, 10, 11, 12):
        assert 'up' in S.line_text(r, row)[0]


@pytest.mark.parametrize("seed", SEEDS)
def test_chasm_is_misted_sightlined_and_unwalkable(seed):
    from vimny.engine.motion import _vision_flood
    r = _room(seed)
    visible = _vision_flood(r, *r.spawn_pos)
    for row in (1, 2):
        assert not any(r.is_passable(row, c) for c in range(r.cols))
        for ru in r._char_runs_by_row.get(row, []):
            for i in range(len(ru.symbols)):
                cell = (row, ru.col + i)
                assert cell in r.fog_cells and cell in r.underwater_cells
                assert cell in visible                   # the stone law, earned


# ── the driven canonical ──────────────────────────────────────────────────────

@pytest.mark.parametrize("seed", SEEDS)
def test_canonical_run_wins_at_par(seed, monkeypatch):
    d = _fresh(seed)
    result = _drive(d, _tape_keys(d.rooms[0].answer), monkeypatch)
    assert result['won'] and result['stars'] == 2


def test_par_boundary_is_exact(monkeypatch):
    d = _fresh(0)
    d.rooms[0].par = _RV_PAR - 1
    result = _drive(d, _tape_keys(d.rooms[0].answer), monkeypatch)
    assert result['won'] and result['stars'] == 1


@pytest.mark.parametrize("seed", SEEDS)
def test_admin_karaoke_stays_in_sync(seed, monkeypatch):
    d = _fresh(seed)
    room = d.rooms[0]
    result = _drive(d, _tape_keys(room.answer), monkeypatch, player_name='admin')
    assert result['won']
    assert not room.answer_diverged
    assert room.answer_pos == len(room.answer.replace(' ', ''))


# ── rivals: the shortcut roads all lose or wreck the song ─────────────────────

_TOUR = ':1j<CR>:1y<CR>p3jp3jp3jpj$'                     # join, yank, the paste tour


def test_blanket_substitute_wrecks_the_build_verse(monkeypatch):
    # :%s/up/down/g → "Build it down with wood and clay" — the seal stays shut.
    d = _fresh(0)
    result = _drive(d, _K(':%s/up/down/g<CR>' + _TOUR), monkeypatch)
    assert not result['won']
    r = d.rooms[0]
    assert any('Build it down' in S.line_text(r, row)[0]
               for row in range(r.rows))


def test_global_mend_wrecks_the_key_verse(monkeypatch):
    d = _fresh(0)
    result = _drive(d, _K(':g/up/s//down/g<CR>' + _TOUR), monkeypatch)
    assert not result['won']


def test_wide_ranged_repeat_wrecks_the_middle(monkeypatch):
    # :4,15&& sweeps the build and key verses too — no single range serves.
    d = _fresh(0)
    result = _drive(d, _K(':13,15s/up/down/g<CR>:4,15&&<CR>' + _TOUR), monkeypatch)
    assert not result['won']


def test_ranged_substitute_longhand_wins_one_star(monkeypatch):
    # The longhand road: two full ranged :s, no repeat family — lawful,
    # well over par 41, inside budget 60 (the second :s parks at the reprise,
    # so the tour needs a 9k walk back to verse one's end first).
    d = _fresh(0)
    keys = _K(':4,6s/up/down/g<CR>:13,15s/up/down/g<CR>:1j<CR>:1y<CR>9kp3jp3jp3jpj$')
    result = _drive(d, keys, monkeypatch)
    assert result['won'] and result['stars'] == 1


def test_copied_chasm_slab_cannot_serve(monkeypatch):
    # :t ferries the joined refrain in still MISTED — text off the floor
    # never completes the song; only :1y + the p tour lays it down.
    d = _fresh(0)
    keys = _K(':13,15s/up/down/g<CR>:4,6&&<CR>:1j<CR>:1t5<CR>:1t9<CR>:1t13<CR>:1t17<CR>j$')
    result = _drive(d, keys, monkeypatch)
    assert not result['won']


# ── curriculum ────────────────────────────────────────────────────────────────

def test_curriculum_entry():
    from vimny.content.levels import _BY_SLUG, known_commands
    lv = _BY_SLUG['refrain_vault']
    assert lv['display'] == '42'
    assert lv['teaches'] == []                     # the ex_range kit + & family
    known = set(known_commands('refrain_vault'))
    assert 'ex_range' in known and 'subst' in known


@pytest.mark.parametrize("seed", SEEDS)
def test_the_chasm_lines_are_readable_through_the_mist(
        seed, monkeypatch, capsys):
    """The refrain's twin of the Shelving fix (2026-08-23): the torn chasm's
    lines — including the one `:1j|1y` yanks — border only walls and the
    misted water course, so no open cell ever discovers them. The haze hides
    TERRAIN, never WRITING: ink renders on frame one, discovered or not."""
    dungeon = build_dungeon_refrain_vault(seed)
    room = dungeon.rooms[0]
    chasm = next(ru for ru in room.char_runs if ru.row == 2)
    assert (chasm.row, chasm.col) in room.underwater_cells, 'precondition: under mist'
    monkeypatch.setattr(main.time, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(Terminal, 'height', property(lambda self: 45))
    monkeypatch.setattr(Terminal, 'width', property(lambda self: 120))
    term = Terminal()
    import vimny.render.colors as _C
    _C.init(term)                       # the real renderer paints this frame
    it = iter(_K(':wq\r'))
    monkeypatch.setattr(term, 'inkey', lambda *a, **k: next(it, Keystroke('')))
    main.run_dungeon(term, 'refrain_vault', {}, player_name='Scribe',
                     _dungeon=dungeon)
    frame = capsys.readouterr().out
    assert ''.join(chasm.symbols) in frame, \
        'the yank-source line must render on frame one, discovered or not'


@pytest.mark.parametrize("seed", SEEDS)
def test_misted_text_wears_the_haze(seed, monkeypatch, capsys):
    """The chasm verse renders legible through the mist (see the test above),
    but legibility alone made it look like ORDINARY floor text — nothing told
    the eye this is weather you cannot walk, search, or cut. Hazed glyphs now
    wear mist_bg, the same lifted grey a discovered channel wears."""
    dungeon = build_dungeon_refrain_vault(seed)
    monkeypatch.setattr(main.time, 'sleep', lambda *a, **k: None)
    monkeypatch.setattr(Terminal, 'height', property(lambda self: 45))
    monkeypatch.setattr(Terminal, 'width', property(lambda self: 120))
    term = Terminal()
    import vimny.render.colors as C
    C.init(Terminal(force_styling=True))   # real escapes, not headless blanks
    it = iter(_K(':wq\r'))
    monkeypatch.setattr(term, 'inkey', lambda *a, **k: next(it, Keystroke('')))
    main.run_dungeon(term, 'refrain_vault', {}, player_name='Scribe',
                     _dungeon=dungeon)
    frame = capsys.readouterr().out
    # The first chasm glyph ('m' of 'my', row 1 col 8) must carry mist slate.
    # (No reset after it: the style runs on through the rest of the word.)
    hazed = C.underwater_bg() + C.rune_ancient() + 'm'
    assert hazed in frame, 'the chasm verse must render wearing the haze'



@pytest.mark.parametrize("seed", SEEDS)
def test_the_water_runs_bank_to_bank_and_the_pool_shows_with_the_course(seed):
    """Row 3's course reaches col 1, and a decorative pool fills row 2's east
    sheet (cols 6-24). Water discovers as ONE: the pool has no open shore of
    its own, but it feeds the course the player sees at spawn — so the whole
    body shows together. And a glyph at the waterline ('.' of 'lady.') still
    renders as ink, never as a swallowed wave."""
    room = cached_room('build_dungeon_refrain_vault', seed)
    from vimny.engine.world import CellType
    lo, hi = _RV_BAND
    assert room.cells[_RV_WTR][lo] == CellType.WATER
    assert room.cells[_RV_WTR][hi - 1] == CellType.WATER
    assert room.cells[_RV_WTR][lo - 1] != CellType.WATER, 'west of the sheet'
    assert room.cells[_RV_WTR][hi] != CellType.WATER, 'east of the sheet'
    for c in range(lo, hi):
        assert (_RV_WTR, c) in room.underwater_cells
    assert all(room.cells[1][c] == CellType.WATER for c in range(16, 35))
    assert room.cells[1][15] == CellType.FLOOR, 'the pool starts where asked'
    assert room.cells[2][6] == CellType.FLOOR, 'row 2 stays floor: the join eats it'
    # The pool renders because its row carries ink — the verse IS its
    # shoreline ('my fair' / 'lady.' both live up here with it).
    assert room._char_runs_by_row.get(1)
    assert all((1, c) in room.underwater_cells for c in range(16, 35))


@pytest.mark.parametrize("seed", SEEDS)
def test_the_bar_law_chains_whatever_vim_allows(seed):
    """`:1j|1y` was always legal; the :bar law is GENERAL — any statement
    count chains, each riding its own turn through the ordinary pipeline
    (gates, ticks, messages), and the whole line pays for itself once. So
    the mending can be said three ways for the same par: split lines, the
    shipped two-command bar, or one long chain."""
    head = ':set<Space>nu<CR> '
    tail = ' p 3j p 3j p 3j p j $'
    forms = [
        ':13,15s/up/down/g<CR> :4,6&&<CR> :1j|1y<CR>',   # the shipped route
        ':13,15s/up/down/g|4,6&&|1j|1y<CR>',             # one long chain
        ':13,15s/up/down/g<CR> :4,6&&<CR> :1j<CR>:1y<CR>',  # all split
    ]
    from vimny.sharing.replay import replay_tape
    for form in forms:
        res = replay_tape(build_dungeon_refrain_vault(seed),
                          'refrain_vault', head + form + tail)
        assert res.won and res.spent == _RV_PAR, (form, res.won, res.spent)
