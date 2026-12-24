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

"""Nothing a player or author made may vanish because two names met at one
file: drafts, layouts and saves each refuse, or keep apart, a collision."""
import json

import pytest
from blessed import Terminal
from blessed.keyboard import Keystroke

import vimny.game as main
from vimny.engine.player import Player
from vimny.save import save_manager as SM
from vimny.sharing import draft as DRAFT
from tests.test_forge import _forge_session


@pytest.fixture
def home(tmp_path, monkeypatch):
    for attr, sub in (('SAVES_DIR', 'saves'), ('LAYOUTS_DIR', 'layouts')):
        monkeypatch.setattr(SM, attr, tmp_path / sub)
    monkeypatch.setattr(DRAFT, 'DRAFTS_DIR', tmp_path / 'drafts')
    return tmp_path


# ── drafts ────────────────────────────────────────────────────────────────────

def test_a_refused_wq_keeps_the_forge_open(home):
    """The collision refuses the write, so it must refuse the quit too."""
    DRAFT.create('a b')
    d = DRAFT.create('other')
    tally = {}
    # If :wq still quit, the keys after it would be left unread.
    _forge_session(d, ':name a b!\r:wq\r:name kept\r:wq\r', tally=tally)
    assert tally['read'] == tally['total']
    assert DRAFT.load(DRAFT.DRAFTS_DIR / 'kept.json').level.name == 'kept'
    assert DRAFT.load(DRAFT.DRAFTS_DIR / 'a_b.json').level.name == 'a b'


def test_creating_a_draft_never_overwrites_one(home):
    first = DRAFT.create('Twin', author='first')
    with pytest.raises(DRAFT.DraftNameCollision, match='already exists'):
        DRAFT.create('Twin', author='second')
    assert DRAFT.load(first.path).level.author == 'first'


def _overworld(monkeypatch, row_type, script):
    """Stand on the first `row_type` row, type `script`, quit; return errors."""
    errors = []
    player = Player(name='admin')
    state = {}

    def _render(term, pl, progress, cursor, lines, **k):
        state['lines'] = lines
        if player.error:
            errors.append(player.error)
        return (k.get('scroll_offset', 0), 0, 0)

    monkeypatch.setattr(main, 'render_overworld', _render)
    monkeypatch.setattr(main, 'community_levels', lambda: [])
    term = Terminal(force_styling=False)
    keys = []

    def _inkey(*a, **k):
        if not state.get('typed'):
            state['typed'] = True
            row = next(i for i, ln in enumerate(state['lines'])
                       if ln['type'] == row_type)
            keys.extend(f'{row + 1}G' + script + ':q\r')
        return Keystroke(keys.pop(0))

    monkeypatch.setattr(term, 'inkey', _inkey)
    main.run_overworld(term, player, {})
    return errors


def test_the_overworld_reports_a_draft_rename_collision(home, monkeypatch):
    DRAFT.create('aa')
    DRAFT.create('bb')
    errors = _overworld(monkeypatch, 'draft', 'R\x7f\x7fbb\r')
    assert any('pick another name' in e for e in errors)
    assert sorted(d.name for d in DRAFT.list_drafts()) == ['aa', 'bb']


def test_the_overworld_reports_a_new_draft_collision(home, monkeypatch):
    DRAFT.create('aa', author='first')
    errors = _overworld(monkeypatch, 'draft', '%aa\r')
    assert any('already exists' in e for e in errors)
    assert DRAFT.list_drafts()[0].level.author == 'first'


# ── layouts ───────────────────────────────────────────────────────────────────

def test_renaming_a_layout_onto_another_is_refused(home, monkeypatch):
    SM.save_layout('aa', {'n': 1})
    SM.save_layout('bb', {'n': 2})
    errors = _overworld(monkeypatch, 'custom', 'R\x7f\x7fbb\r')
    assert any('Could not rename' in e for e in errors)
    assert [(l['layout_name'], l['n']) for l in SM.list_layouts()] == [('aa', 1), ('bb', 2)]


def test_a_layout_may_still_change_case_in_place(home):
    SM.save_layout('one', {'n': 1})
    assert SM.rename_layout('one', 'One') is True
    assert [l['layout_name'] for l in SM.list_layouts()] == ['One']


# ── saves ─────────────────────────────────────────────────────────────────────

def test_names_the_slug_cannot_spell_keep_their_own_saves(home):
    names = ['Jos', 'José', '日本', 'Łę', 'Anna']
    for n in names:
        SM.save_for(n, {'player_name': n, 'progress': {'who': n}})
    assert [SM.load_for(n)['progress']['who'] for n in names] == names
    assert SM._path('Jos').name == 'jos.json'         # spellable names do not move


def test_an_existing_save_at_the_plain_slug_is_still_found(home):
    old = SM.SAVES_DIR / 'jos.json'
    SM.atomic_write(old, json.dumps({'player_name': 'José', 'progress': {}}))
    assert SM._path('José') == old
    SM.save_progress({'gold': 3}, 'José')
    assert [p.name for p in SM.SAVES_DIR.glob('*.json')] == ['jos.json']


def test_a_deleted_player_stays_deleted(home):
    SM.save_for('Bob', {'player_name': 'Bob'})
    SM.touch_loaded('Bob')                            # the second write leaves a .bak
    assert SM.delete_save('Bob') is True
    assert SM.load_for('Bob') is None


def test_a_save_that_is_not_an_object_is_listed_as_corrupt(home):
    SM.save_for('José', {'player_name': 'José'})
    path = SM._path('José')
    path.write_text('[]', encoding='utf-8')
    (listed,) = SM.list_saves()
    assert listed['_corrupt']
    assert SM.delete_save(listed['player_name']) is True
    assert not path.exists()
