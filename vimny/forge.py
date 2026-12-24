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

"""The authoring commands: `:paint`, `:entity`, `:fill`, `:seal`, `:bolt`, …

`run_dungeon` owns the session. A command here sees it only through a `Bench`,
and `run` answers whether the line was one of these at all, so the caller can
go on to the ordinary ex commands.

**Read `b.room` afresh; never keep it in a local across `b.rebuild()`.** A
rebuild replaces the dungeon, and a room held from before it is one that nobody
is looking at any more.
"""
from __future__ import annotations
import re

import vimny.game as G          # late-bound: the game imports this module too
import vimny.sharing.draft as DRAFT
import vimny.sharing.format as LF
import vimny.sharing.submit as SUBMIT
from vimny.engine.editor import (PAINT_KINDS, _merge_adjacent_char_runs, in_fill,
                                 slot_at)
from vimny.engine.modes import Mode
from vimny.engine.world import CharRun, Entity, Seal, canonical_kind
from vimny.generation.room_gen import RUNE_CHAR
from vimny.render.utils import inner_w
from vimny.sharing.vocab import LINE_POOLS, POOLS, min_saying_width


class Bench:
    """What an authoring command may touch of the running session."""

    def __init__(self, term, level: str, player_name: str, draft, *,
                 live, push, checkpoint, rebuild):
        self.term        = term
        self.level       = level          # the slug the session runs under
        self.player_name = player_name
        self.draft       = draft          # None for `:edit` on an ordinary level
        self._live       = live           # () -> (dungeon, room, player, edit_mode)
        self.push        = push           # queue a message
        self.checkpoint  = checkpoint     # call before changing the room
        self.rebuild     = rebuild        # re-grow the draft; '' or why it could not

    @property
    def dungeon(self):
        return self._live()[0]

    @property
    def room(self):
        return self._live()[1]

    @property
    def player(self):
        return self._live()[2]

    @property
    def editing(self) -> bool:
        return self._live()[3]

    def pick_one(self, title: str, options: list) -> str:
        return G._pick_one(self.term, inner_w(self.term), self.term.height - 8,
                           title, options) or ''

    def region(self) -> tuple | None:
        """The last VISUAL selection as (r1, c1, r2, c2): what `'<,'>` means.

        LINEWISE means the whole line, so its columns are the row's full width
        and not the two cells the cursor happened to sit between, which is all
        `'<,'>` records for it. Reading them literally is how `V` came out as
        "cols 1-1"."""
        a, b = self.player.last_visual_anchor, self.player.last_visual_cursor
        if a is None or b is None:
            return None
        if self.player.last_visual_mode == Mode.VISUAL_LINE:
            c1, c2 = 0, self.room.cols - 1
        else:
            c1, c2 = min(a[1], b[1]), max(a[1], b[1])
        return min(a[0], b[0]), c1, max(a[0], b[0]), c2


# ── Painting the map (any `:edit` session) ────────────────────────────────────

def _rune(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    kind, via = cmd[4:].strip().lower(), ''
    if not kind:
        # Bare `:rune` asks which runes exist, and the list is the answer —
        # same as a bare `:paint` or `:entity`.
        kind = b.pick_one('place a rune', G._RUNE_NOTES)
        via = f'   (:rune {kind})' if kind else ''
    room, r, c = b.room, b.player.row, b.player.col
    if not kind:
        b.push('')                                # backed out of the picker
    elif kind not in RUNE_CHAR:
        b.push(f'Unknown rune kind: {kind}  ({"|".join(RUNE_CHAR)})')
    elif in_fill(room, r, c):
        b.push('A fill grows that text — :fill! to make it yours.')
    else:
        b.checkpoint()
        existing = room.char_run_at(r, c)
        if existing:
            room.remove_char_run(existing)
        room.add_char_run(CharRun(row=r, col=c, symbols=(RUNE_CHAR[kind],), kind=kind))
        _merge_adjacent_char_runs(room, r)
        b.push(f'Placed {kind} rune.' + via)


def _paint(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:paint <kind>` lays terrain down by NAME, where `s` used to walk a fixed
    ring. A ring can only reach what someone remembered to thread onto it —
    sunken water was in the engine, drawn by the renderer, reachable by no key —
    and it cannot answer "what else is there?". A name can, and takes the
    `'<,'>` range the way `:fill` does, so a river is one command and not a lap
    of the cycle per cell."""
    room, player = b.room, b.player
    kind  = rcmd[6:].strip().lower()
    cells = G._range_cells(room, player) if vrange else [(player.row, player.col)]
    if rcmd.endswith('?'):
        tally: dict = {}
        for r, c in cells:
            name = G._paint_name(room, r, c)
            tally[name] = tally.get(name, 0) + 1
        b.push(', '.join(f'{n} × {k}' if n > 1 else k for k, n in sorted(tally.items()))
               or 'Nothing there.')
        return
    via = ''
    if not kind:
        # A bare `:paint` is the question "what can I lay down?", and the
        # palette answers it by composing the command, then names the line that
        # would have done the same thing — the one thing the screen cannot show.
        kind = b.pick_one('paint a cell', [(k, v[2]) for k, v in PAINT_KINDS.items()])
        if not kind:
            b.push('')                            # backed out of the picker
            return
        via = f'   (:paint {kind})'
    if kind not in PAINT_KINDS:
        b.push(G._paint_complaint(kind))
        return
    b.checkpoint()
    b.push(G._paint_cells(room, cells, kind) + via)


def _entity(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:entity` is `:set`, applied to the cell under the cursor:

      :entity goblin tag=echo hp=3   place, configured
      :entity tag=gold               retune what is already here
      :entity?                       what is here, non-defaults only
      :entity!                       remove it
      :entity                        the palette, as a picker

    Same read/write/clear split the forge's metadata commands already use, and
    the same one the game teaches at the Archivist's Library — so the authoring
    bench is not a second language bolted onto a Vim game.

    `?` and `!` take the range too. A question asked of a selection is answered
    about the selection (a tally, not the one cell the cursor happens to be on),
    and `:'<,'>entity!` is the eraser the ranged placement needs — put a rank
    down, look at it, sweep it away."""
    room, player = b.room, b.player
    here = room.entity_at(player.row, player.col)
    if rcmd.rstrip('?!') != 'entity':
        _entity_write(b, rcmd[7:].split(), here, vrange)
        return
    if not rcmd.endswith(('?', '!')):
        # A bare `:entity` opens the palette. It is a question ("what can I
        # place?"), and a list is the answer — but the answer is delivered by
        # running the command, so nothing here is reachable only through the menu.
        via = G._pick_entity(b.term, inner_w(b.term), b.term.height - 8,
                             custom=b.draft.level.vocabulary if b.draft else ())
        if via.split():
            _entity_write(b, via.split(), here, vrange, via=via)
        else:
            b.push('')                            # cancelled out of the picker
        return

    sel = G._entity_cells(room, player) if vrange else []
    if rcmd.endswith('?'):
        if not vrange:
            b.push(G._describe_entity(here) if here else 'Nothing here.')
            return
        tally: dict = {}
        for r, c in sel:
            e = room.entity_at(r, c)
            if e is not None:
                tally[e.kind] = tally.get(e.kind, 0) + 1
        b.push(', '.join(f'{n} × {k}' for k, n in sorted(tally.items()))
               + f'  ({len(sel)} cells)' if tally
               else f'Nothing in those {len(sel)} cells.')
        return

    swept = set(sel)
    gone = ([e for e in room.entities if (e.row, e.col) in swept] if vrange
            else [here] if here is not None else [])
    if not gone:
        b.push('Nothing here to remove.')
        return
    b.checkpoint()
    for e in gone:
        room.entities.remove(e)
    room.rebuild_indexes()
    b.push(f'Removed {gone[0].kind}.' if len(gone) == 1
           else f'Removed {len(gone)} entities.')


def _entity_write(b: Bench, toks: list, here, vrange: bool, via: str = '') -> None:
    """Place (`toks` opens with a kind) or retune (fields only)."""
    room, player = b.room, b.player
    kind = ''
    if '=' not in toks[0]:
        # …through the rename map, so `:entity chest` still means what it meant
        # when the docs said it did. A kind the picker chose is already canonical.
        kind = toks[0] if via else canonical_kind(toks[0].lower())
        toks = toks[1:]
    if kind and kind not in G._ENTITY_PALETTE:
        b.push(f'Unknown entity kind: {kind}  ({"|".join(G._ENTITY_PALETTE)})')
        return
    if not kind and here is None and not vrange:
        b.push('Nothing here to change — name a kind to place one '
               '(:entity for the list).')
        return
    # WITH a range, the command addresses every standable cell of the selection
    # instead of the one under the cursor — a rank of goblins, a row of chests,
    # a wall of coins, in one command. It is the same region `:fill` takes, and
    # it means the same thing: the shape you drew. Walls and water are skipped
    # rather than refused, so a selection swept across a room places into the
    # room and not into its masonry.
    targets = (G._entity_cells(room, player) if vrange
               else [(player.row, player.col)])
    if not targets:
        b.push('Nothing standable in that selection.')
        return

    b.checkpoint()
    bad, made = [], []
    for r, c in targets:
        ent = room.entity_at(r, c)
        if kind:
            if ent is not None:
                room.entities.remove(ent)
                room.rebuild_indexes()
            ent = Entity(kind=kind, row=r, col=c, **G._ENTITY_PALETTE[kind][0])
            room.add_entity(ent)
        elif ent is None:
            continue                              # retune skips an empty cell
        made.append(ent)
        for tok in toks:
            field, eq, value = tok.partition('=')
            if not eq or field not in G._ENTITY_SETTABLE:
                bad.append(f'{tok} (try {"/".join(G._ENTITY_SETTABLE)})')
                continue
            why = G._entity_field(ent, field, value)
            if why:
                bad.append(why)
        if bad:
            break                                 # one bad field is bad for all

    # After a MENU placement, name the command that would have done the same
    # thing. It is the one piece of information the screen cannot show, and it
    # is how the picker teaches its own way out of being needed. Over a RANGE,
    # the count is that piece instead: a `V` across a wide room holds more cells
    # than it looks like it does, and `u` is the answer if it is wrong.
    if bad:
        b.push('; '.join(dict.fromkeys(bad)))
    elif len(made) > 1:
        b.push(f'{len(made)} × {made[-1].kind} {"placed" if kind else "set"} '
               f'over {len(targets)} cells.')
    elif not made:
        b.push('Nothing in that selection to change.')
    else:
        b.push(f'Placed by  :entity {via}' if via
               else f'{"Placed" if kind else "Set"}: {G._describe_entity(made[-1])}')


# ── The draft: what a Room cannot hold ────────────────────────────────────────
# These only exist when a DRAFT is open. Everything they touch is the declarative
# half of a level (fills, vocabulary, who it is for, what it teaches) — plus the
# two positions the editor could never set at all.

def _spawn_or_exit(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    room, here = b.room, (b.player.row, b.player.col)
    b.checkpoint()
    if cmd == 'spawn':
        room.spawn_pos = here
    else:
        for e in [e for e in room.entities if e.kind == 'exit']:
            room.remove_entity(e)
        room.exit_pos = here
        room.add_entity(Entity(kind='exit', row=here[0], col=here[1], hp=1, alive=True))
        room.rebuild_indexes()
    b.push(f'{cmd.capitalize()} moved here.')


def _fill(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    args = rcmd.split()[1:]
    if rcmd == 'fill?':
        _fill_ask(b)
    elif rcmd == 'fill!':
        _fill_bake(b)
    elif args and all('=' in a for a in args):
        _fill_retune(b, args)
    else:
        _fill_new(b, args)


def _fill_ask(b: Bench) -> None:
    """What grows here — the directive, not the words. The words are re-rolled
    on every build; the directive is the thing the author wrote and the only
    thing they can change."""
    f = in_fill(b.room, b.player.row, b.player.col)
    if f is None:
        n = len(b.draft.level.fills)
        b.push('No fill here. ' + (f'{n} in this level.' if n else 'None in this level.'))
        return
    r1, c1, r2, c2 = f.region
    lo, hi = f.length
    b.push(f':fill {f.pool}'
           + ('' if f.pool in LINE_POOLS else f' {lo}-{hi}')
           + (f' {f.spacing}' if f.spacing != 1 else '')
           + f'   rows {r1}-{r2}, cols {c1}-{c2}'
           + f'  ({(r2 - r1 + 1) * (c2 - c1 + 1)} cells)')
    # And, standing on a word: the reference a tape would use for it. Nobody can
    # count to slot 23 by eye, and a tape that names the wrong word fails at
    # :check with a message about par rather than about miscounting.
    n, k, word = slot_at(b.room, b.player.row, b.player.col)
    if k is None:
        b.push('Stand on a word to be told its slot.')
    elif lo != hi:
        b.push(f'This is {word!r} — but a tape cannot name it while this fill grows '
               f'{lo}-{hi} letter words: par would be a different number for every '
               f'player. :fill length={len(word)} to settle it.')
    else:
        b.push(f'{word!r} is <fill{n}.{k}> — write that in the solution and every '
               'player types their own.')


def _fill_bake(b: Bench) -> None:
    """Bake the fill under the cursor: its words stop being grown from the seed
    and become text the author owns and can edit."""
    room = b.room
    f = LF.in_fill(room, b.player.row, b.player.col)
    if f is None:
        b.push('No fill under the cursor.')
        return
    kept = [{'row': ru.row, 'col': ru.col, 'symbols': list(ru.symbols), 'kind': ru.kind}
            for ru in room.char_runs if f.covers(ru.row, ru.col)]
    DRAFT.sync(b.draft, room)                     # keep what was painted
    level = b.draft.level
    level.fills.remove(f)
    level.char_runs = list(level.char_runs) + kept
    b.rebuild()
    b.push(f'Fill dropped — its {len(kept)} word(s) are yours to edit now.')


def _fill_retune(b: Bench, args: list) -> None:
    """`:fill length=4` — retune the fill under the cursor IN PLACE, the way
    `:entity field=value` retunes an entity. Without this the only way to change
    a directive was to re-select the region and `:fill` again, which APPENDS: two
    overlapping directives growing words over each other. The fill keeps its
    index in the list, because that index is what a `<fill0.3>` in the solution
    is pointing at."""
    f = in_fill(b.room, b.player.row, b.player.col)
    if f is None:
        b.push('No fill under the cursor. Stand in one to retune it, or select a '
               'region and :fill <pool> to make a new one.')
        return
    i  = b.draft.level.fills.index(f)
    kw = dict(pool=f.pool, length=f.length, spacing=f.spacing, kind=f.kind)
    bad = ''
    for arg in args:
        key, _, value = arg.partition('=')
        if key == 'pool':
            if value not in POOLS:
                bad = f'Unknown pool: {value}  ({"|".join(POOLS)})'
            kw['pool'] = value
        elif key == 'length':
            length = _lengths(value)
            if length is None:
                bad = (f'length={value}: write one number for words all the same '
                       'length, or lo-hi for a range.')
            else:
                kw['length'] = length
        elif key == 'spacing' and value.isdigit():
            kw['spacing'] = int(value)
        else:
            bad = f'{arg}: a fill has pool, length and spacing.'
    if bad:
        b.push(bad)
        return
    new = LF.Fill(region=f.region, **kw)
    DRAFT.sync(b.draft, b.room)                   # keep what was painted
    b.draft.level.fills[i] = new
    err = b.rebuild()
    if err:
        b.draft.level.fills[i] = f
        b.rebuild()
        b.push(f'Fill refused — {err}')
        return
    lo, hi = new.length
    b.push(f'fill[{i}]: {new.pool} ' + (f'{lo}' if lo == hi else f'{lo}-{hi}')
           + f' letters, spacing {new.spacing} — '
           + ('a tape may name these words now.' if lo == hi
              else 'a tape cannot name words of a rolled length.'))


def _lengths(text: str) -> tuple | None:
    """`4` or `3-6` as (lo, hi); None if it is neither."""
    parts = text.split('-')
    if len(parts) > 2 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[-1])


def _fill_new(b: Bench, args: list) -> None:
    """`:fill <pool> [lo-hi] [spacing]` over the last VISUAL selection — the same
    region `gv` would bring back, which is what `'<,'>` means everywhere else in
    Vim. Written with or without that range: `:'<,'>fill plain` is what typing
    `:` straight from the selection gives you, and it says out loud the thing
    the bare form only implies."""
    region = b.region()
    if region is None:
        b.push('Select the region in VISUAL first, then :fill <pool>.')
        return
    vocabulary = b.draft.level.vocabulary
    via = ''
    if args:
        pool, rest = args[0], args[1:]
    else:
        # A bare `:fill` used to mean `:fill plain` silently. It is a question —
        # which pools are there? — and the picker answers it, then names the
        # line it stood for.
        pool, rest = b.pick_one('fill the selection from',
                                [(p, G._POOL_NOTES.get(p, '')) for p in POOLS]), []
        via = f'   (:fill {pool})' if pool else ''
        # Second step: how long the words are. It belongs in the menu because it
        # is not a detail — a single length is what lets a solution NAME one of
        # these words (`<fill0.3>`), and an author who never learns that meets it
        # as a refusal at :check instead. A saying pool has no say in its own
        # lengths, and a custom pool takes them from the author's own words, so
        # neither is asked.
        if pool and pool not in LINE_POOLS and not (pool == 'custom' and vocabulary):
            length = b.pick_one(
                'how long are the words',
                [('3-6', 'mixed — no tape can name these words')]
                + [(f'{n}-{n}', f'all {n} letters — a tape can name them')
                   for n in (3, 4, 5, 6)])
            if length:
                rest = [length]
                via  = f'   (:fill {pool} {length})'
            else:
                pool = ''                         # backed out of the step
    if not pool:
        b.push('')                                # backed out of the picker
        return
    if pool not in POOLS:
        b.push(f'Unknown pool: {pool}  ({"|".join(POOLS)})')
        return

    # A custom pool defaults to the lengths the author's own words HAVE. The
    # stock 3-6 is right for the shipped pools and wrong for a hand-written list:
    # `:vocab chat chien oiseau` has nothing 3 long, and a fill asking for one
    # would quietly get the nearest-length fallback instead of the words the
    # author just typed.
    lo, hi, spacing = 3, 6, 1
    if pool == 'custom' and vocabulary:
        lo, hi = min(map(len, vocabulary)), max(map(len, vocabulary))
    for arg in rest:
        if arg.isdigit():
            spacing = int(arg)
        elif '-' in arg and _lengths(arg):
            lo, hi = _lengths(arg)
        else:
            b.push(f'{arg}: after the pool, write lengths as lo-hi and then a '
                   'spacing number.')
            return

    r1, c1, r2, c2 = region
    need = min_saying_width(pool) if pool in LINE_POOLS else 0
    if need and c2 - c1 + 1 < need:
        # A line pool lays whole sayings. Too narrow and nothing at all would
        # grow — which reads, on screen, exactly like a fill that did not take.
        b.push(f'{pool} lays whole sayings — the shortest needs {need} columns and '
               f'this selection is {c2 - c1 + 1} wide.')
        return
    f = LF.Fill(region=region, pool=pool, length=(lo, hi), spacing=spacing)
    DRAFT.sync(b.draft, b.room)                   # keep what was painted
    b.draft.level.fills.append(f)
    err = b.rebuild()
    if err:
        b.draft.level.fills.remove(f)
        b.push(f'Fill refused — {err}')
    else:
        b.push(f'Fill: {pool} {lo}-{hi} over rows {r1}-{r2}, cols {c1}-{c2}.' + via)


# ── Seals: a condition, and the door it opens ─────────────────────────────────
# Two commands, because the condition and the door are in two different places
# and no single gesture can point at both. `:seal`, `:gone` and `:shape` ARM a
# condition; `:on-open` and `:fuel` add to it; `:bolt` drives it home.

def _unbolt_here(b: Bench) -> None:
    """`:seal!` / `:shape!` — drop every seal that bolts the cursor cell."""
    here = (b.player.row, b.player.col)
    seals = [s for s in getattr(b.room, 'seals', ()) if here in s.opens]
    if not seals:
        b.push('No seal bolts this cell.')
        return
    DRAFT.sync(b.draft, b.room)
    for s in seals:
        b.draft.level.seals.remove(s)
    b.rebuild()
    b.push(f'Seal removed — {len(seals)} condition(s) gone.')


def _seal(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:seal <text>` over the last VISUAL selection arms a text-match door:
    while that region reads <text>, the cells you then `:bolt` stand open.

    A leading `*` means "somewhere in the region" rather than "the region reads
    exactly this" — the glob sense it has everywhere else. Write a literal one
    as `\\*`."""
    text = rcmd[5:].strip()
    if rcmd == 'seal?':
        suffix = {'exact': '', 'contains': ' (contains)',
                  'braziers': ' (braziers)', 'gone': ' (gone)'}
        b.push('; '.join(
            f'{s.match!r} @ ' + ' '.join(f'{r},{c}' for r, c in s.opens)
            + suffix.get(s.mode, f' ({s.mode})')
            + (f', col{s.head}' if s.head >= 0 else '')
            + (f', pin{s.at}' if s.at >= 0 else '')
            + (f' ← after {len(s.requires)}' if s.requires else '')
            for s in getattr(b.room, 'seals', ())) or 'No seals in this level.')
        return
    if rcmd == 'seal!':
        _unbolt_here(b)
        return
    if not text or rcmd.rstrip('?!') == 'seal':
        b.push('Usage: :seal [xN] [@col] [|col] [*]<text> — over a VISUAL selection '
               'it reads that region; with no selection, ANY floor row.')
        return

    # Grammar, in the order the usage line prints: [xN] [@col] [|col] [*]<text>.
    # Flags first, then the glob star, then the words. A leading `\` quotes the
    # rest, so a password may begin flag-shaped ('\x2 mark it' reads the words,
    # not a count).
    #   xN — N DISTINCT floor rows must read true (the Y p door: the source verse
    #        is not a proof)
    #   @C — a reading row's first glyph sits at column C (the << door: the
    #        margin IS the test)
    #   |C — the target stands with its first glyph AT column C, west of it
    #        invisible (the plumb-line doors: i+junk shoving the word onto the
    #        line is a legal route)
    mode, times, head, pin = 'exact', 1, -1, -1
    if text.startswith('\\'):
        text = text[1:]
    else:
        while m := re.match(r'([x@|])(\d+)(?=\s|$)', text):
            n = int(m.group(2))
            if m.group(1) == 'x':
                times = max(1, n)
            elif m.group(1) == '@':
                head = n
            else:
                pin = n
            text = text[m.end():].lstrip()
        if text.startswith('*'):
            mode, text = 'contains', text[1:]
    text   = text.strip()
    region = b.region()
    if not text:
        b.push('Armed nothing — after any x/@/| flags, :seal still needs the text '
               'itself.')
    elif head >= 0 and pin >= 0:
        b.push('A seal may name a margin (@) or a pin (|), not both — one wants the '
               'row to START there, the other only the target.')
    elif region is None:
        # No selection: the whole floor is the page. This is how every
        # exact-chassis door reads — floor rows only, never plaques, and
        # row-agnostic because dd, J, o and p all shift rows.
        b.draft._pending_seal = ((), (text,) * times, mode, head, pin)
        b.push('Seal armed on ANY floor row'
               + ('' if times == 1 else f' — on {times} of them at once')
               + ('' if head < 0 else f', first glyph at column {head}')
               + ('' if pin < 0 else f', pinned to column {pin}')
               + ' — stand on the door and :bolt.')
    elif head >= 0 or pin >= 0 or times > 1:
        # A region seal reads its rectangle as ONE collapsed page: no margin to
        # name, no column to pin, and one page standing twice is still one page.
        # Refused where the meaning dies — never a silent no-op.
        b.push('@col, |col and xN need the whole-floor form — a region seal reads '
               'its rectangle as one collapsed page.')
    else:
        r1, c1, r2, c2 = region
        b.draft._pending_seal = (region, (text,), mode, head, pin)
        b.push(f'Seal armed on rows {r1}-{r2}, cols {c1}-{c2} — stand on the door '
               'and :bolt.')


def _gone(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:gone <kind|group> [more...]` arms the LEGION condition: the bolt stands
    open while NO live entity of a named kind stands anywhere in the room. No
    selection is read — this condition has no region; extinction is a whole-room
    fact, which is what makes `u`-restoring a slain goblin re-bar the door. A
    name may also be a GROUP (`:entity goblin group=patrol`): a patrol dies as
    one, so naming it arms one condition over every kind marching in it — mixed
    kinds, one named banner."""
    room   = b.room
    names  = [w for w in rcmd[5:].split() if w != '?']
    kinds  = sorted({e.kind for e in room.entities})
    groups = sorted({e.group for e in room.entities if e.group})
    census = ', '.join(kinds) or '(none)', ', '.join(groups) or '(none)'
    if rcmd.endswith('?') or not names:
        b.push(':gone <kind|group> [more...] arms "none of these still stands"; '
               ':bolt then arms the door itself. Here now — kinds: '
               f'{census[0]}; groups: {census[1]}.')
        return
    want, bad = [], []
    for name in names:
        if name in kinds:
            want.append(name)
        elif name in groups:
            want += [e.kind for e in room.entities if e.group == name]
        else:
            bad.append(name)
    want = list(dict.fromkeys(want))
    if bad:
        b.push('Nothing here is called ' + ', '.join(bad)
               + ' — a bolt naming it would stand open at once. Kinds: '
               f'{census[0]}; groups: {census[1]}.')
    else:
        b.draft._pending_seal = ((), tuple(want), 'gone', -1, -1)
        b.push('Legion armed — no ' + ' nor '.join(want)
               + ' may stand. Stand on the door and :bolt.')


def _shape(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:shape [kind]` arms the SIGIL condition: the bolt stands open while the
    LIVE entities of `kind` (default brazier) stand exactly as the room's do
    right now — the template of (dr, dc) offsets from the crown (the
    top-left-most of them, ever the alphabetical minimum), with nothing standing
    extra inside the sign's box. Place the flames with :entity brazier first.

    A VISUAL SELECTION draws the sign's box. Without one, the whole room is the
    law (every brazier in the level IS the sign — the shipped sigils' rule). With
    one, only the entities inside the selection are captured, and the reading
    bounds itself to the template's own extent: a decorative flame elsewhere in
    the level cannot un-sign it. The box travels with the survivors, so `dip`
    cutting the rows above still leaves the sign readable where it now stands.

    A leading `text` token (e.g. `:shape text brazier`) also captures the
    selection's FLOOR TEXT as a second exact-region seal, so the door wants the
    right entities AND the right page — and it rides the selection as drawn, so
    the page's rectangle must survive the solution's cuts for it to read.

    A bare `:shape` (no kind, no flags) with a selection opens the capture
    picker — same menu law as :entity."""
    room  = b.room
    kinds = sorted({e.kind for e in room.entities})
    known = ', '.join(kinds) or '(none)'
    if rcmd.endswith('?'):
        b.push(':shape [kind] arms the sigil — the live entities of that kind '
               "standing in today's layout (the whole room) OR, draw a VISUAL "
               'selection and the sign is only what you selected; add a leading '
               "'text ' to also capture the selection's floor text. :bolt then arms "
               f'the door itself. Kinds: {known}.')
        return
    if rcmd.endswith('!'):
        _unbolt_here(b)
        return

    # The selection, when there is one, is exactly the author drawing the sign's
    # box: the same last-visual rectangle `:seal` and `:fuel` read.
    sel = b.region()

    def _live_of(kind=None) -> list:
        return [e for e in room.entities
                if e.alive and kind in (None, e.kind)
                and (sel is None or (sel[0] <= e.row <= sel[2]
                                     and sel[1] <= e.col <= sel[3]))]

    rest, via = rcmd[6:].strip(), ''
    if not rest and sel is not None:
        # Bare `:shape` with the box drawn: ask what to capture. The menu answers
        # in its own grammar, so it teaches the command that unneeds it.
        held = sorted({e.kind for e in _live_of()})
        if held:
            rest = b.pick_one(
                'shape the sigil — what the selection holds',
                [(k, f"the selection's live {k} as the sign — entities only")
                 for k in held]
                + [(f'text {k}', f"the selection's live {k} AND its floor text")
                   for k in held])
            if not rest:
                b.push('')                        # backed out of the capture picker
                return
            via = f'   (:shape {rest})'
    tokens = rest.split()
    with_text = bool(tokens) and tokens[0] == 'text' and 'text' not in kinds
    kind = ' '.join(tokens[1:] if with_text else tokens) or 'brazier'
    if with_text and sel is None:
        b.push('The `text` stamp rides a VISUAL selection — draw the box around the '
               f'sign first (or type :shape {kind} for the whole-room sigil).')
        return
    if kind not in kinds:
        b.push(f'Nothing here is called {kind!r} — a shape seal reads the entities '
               f'you place. Kinds: {known}.')
        return
    live = sorted((e.row, e.col) for e in _live_of(kind))
    if not live:
        b.push(f'No live {kind} stands in that selection yet — :entity {kind} puts '
               'the sigil down inside it first.' if sel is not None else
               f'No live {kind} stands yet — :entity {kind} puts the sigil down '
               'first.')
        return
    page = G._seal_region_text(room, Seal(region=sel)).strip() if with_text else None
    if with_text and not page:
        b.push('Nothing readable on the floor of that selection — the `text` stamp '
               'rides glyphs, not walls. Draw the box over floor text, or plain '
               f':shape {kind} for the entities alone.')
        return
    r0, c0  = live[0]
    offsets = tuple((r - r0, c - c0) for r, c in live)
    b.draft._pending_seal = (sel or (), offsets, 'shape', -1, -1)
    b.draft._pending_shape_kind = kind
    if page:
        b.draft._pending_shape_text = (sel, page)
    b.push(f'Sigil armed over {"the selection" if sel else "the whole room"}: '
           f'{len(live)} live {kind} at ' + ' '.join(f'{dr},{dc}' for dr, dc in offsets)
           + (f', and its text {page!r}' if page else '')
           + ' — stand on the door and :bolt.' + via)


def _final(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """THE FINAL SEAL — the Gauntlet's last door, made into a gesture. Individual
    bolts open one proof at a time; the way out wants ALL of them. Stand on the
    final door and `:final`: it bolts this cell behind every seal already in the
    level, in file order. (:seal! on this cell removes it again, like any other
    bolt.)

    The cell-sharing refusal is the same rule :bolt enforces against a seal's own
    region, said from the other side: two doors cannot share one stone."""
    cell = (b.player.row, b.player.col)
    n = len(b.draft.level.seals)
    if not n:
        b.push('Nothing to require yet — arm the bolts first (:seal/:gone, then '
               ':bolt).')
        return
    if any(cell in s.opens for s in b.draft.level.seals):
        b.push('A seal already bolts this cell — two doors cannot share one stone.')
        return
    DRAFT.sync(b.draft, b.room)
    new = Seal(requires=tuple(range(n)), opens=(cell,))
    b.draft.level.seals.append(new)
    err = b.rebuild()
    if err:
        b.draft.level.seals.remove(new)
        b.push(f'Final refused — {err}')
    else:
        b.push(f'The final seal stands: this door wants all {n} bolt(s) open first.')


def _on_open(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """The banner the next :bolt shows when it opens. `:on-open?` reads the armed
    one; a bare `:on-open` clears it. The text rides the seal into the FILE
    (`message:`) — author data now, not an engine secret."""
    if rcmd.endswith('?') and rcmd.rstrip('?') == 'on-open':
        b.push(getattr(b.draft, '_pending_msg', '')
               or 'No custom banner armed.  :on-open <text> arms one.')
        return
    b.draft._pending_msg = rcmd[len('on-open'):].strip()
    b.push(f'Banner armed: {b.draft._pending_msg or "(cleared)"}')


def _fuel(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:fuel` over a visual selection names the cells a flame may be pasted onto
    while the ARMED condition reads true — the fuels-only paste law an author now
    declares (the Wet Ink's `fuels:` cells). Arm a condition first (:seal text,
    :gone kind, or :shape [kind]), select the resting-cells, :fuel, then :bolt —
    the same split of condition and effect that :seal and :bolt already make for
    doors. The selection is CELLS, not entity braziers as such, because a painted
    pedestal is a run, not an entity — the list is exactly the author's say-so of
    where fire may rest. A second :fuel adds cells; :fuel! clears them."""
    region = b.region()
    held   = getattr(b.draft, '_pending_fuel', ())
    if rcmd.endswith('!'):
        b.draft._pending_fuel = ()
        b.push('Fuel cells cleared.')
    elif rcmd.endswith('?'):
        b.push('Armed fuel: ' + (' '.join(f'{r},{c}' for r, c in held)
                                 or '(none — select the cells and :fuel)'))
    elif region is None:
        b.push('Usage: :fuel over a VISUAL selection names the cells a flame may '
               'land on while the armed condition reads true — then :bolt. Arm the '
               'condition first (:seal/:gone/:shape).')
    elif getattr(b.draft, '_pending_seal', None) is None:
        b.push('Nothing armed — :fuel rides a condition you have not armed yet '
               '(:seal <text>, :gone <kind>, or :shape [kind]).')
    else:
        r1, c1, r2, c2 = region
        add = {(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)} - set(held)
        if not add:
            b.push('Those cells are already fuel.')
            return
        b.draft._pending_fuel = tuple(sorted(add | set(held)))
        b.push(f'Fuel armed: {len(add)} more cell(s) a flame may land on '
               f'({len(b.draft._pending_fuel)} total) — :bolt drives the seal home.')


def _bolt(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """Attach cells to the armed seal. The cursor cell on its own, or — with the
    `'<,'>` range — every cell of the selection, which is how a whole WALL is
    wired to one trigger instead of being bolted a cell at a time. Repeatable
    either way: a second `:bolt` widens the same seal rather than making a second
    one."""
    draft, room = b.draft, b.room
    armed = getattr(draft, '_pending_seal', None)
    want  = (G._bolt_cells(room, b.player) if vrange
             else [(b.player.row, b.player.col)])
    if armed is None:
        b.push('Nothing armed — :seal <text> over a selection, or :gone <kind>, '
               'first.')
        return
    if not want:
        b.push('Nothing in that selection to bolt.')
        return
    # The selection SPLITS BY CELL KIND, and that split is the whole unveiling
    # affordance: plain cells become doors (open while true), VEILED cells become
    # reveals (carving legible while true). One command, both effects, because
    # one condition often wants both.
    veiled      = getattr(room, 'veiled_cells', set())
    want_open   = [rc for rc in want if rc not in veiled]
    want_unveil = [rc for rc in want if rc in veiled]
    # A text seal's `match` is the target tuple (one entry per required reading);
    # a gone seal's is the kinds; a shape seal's is the (dr, dc) template.
    region, match, mode, head, pin = armed
    if not isinstance(match, tuple):
        match = (match,)
    kind = getattr(draft, '_pending_shape_kind', 'brazier')
    # An empty region means a WHOLE-FLOOR door — the anyrow scope, which reads
    # floor rows wherever they now stand instead of pinning a rectangle of stone.
    # A shape seal is a whole-room law too, but its own: it reads live entities,
    # never floor rows.
    scope = ('region' if mode == 'shape' or (region and mode != 'gone')
             else 'gone' if mode == 'gone' else 'anyrow')
    if region and mode != 'shape':
        # See the validator: a door inside its own condition opens, becomes
        # walkable, gets written on, and then re-shuts on whatever was written.
        # Catch it here so the author hears it while they can see both. The
        # overlap is REFUSED rather than quietly dropped — the selection is the
        # author saying which cells they mean, and silently meaning fewer is how
        # a wall ends up with a hole in it nobody put there.
        #
        # A shape seal is exempt, there and here: it reads ENTITIES, and its
        # reading re-derives from wherever the sign now stands, so there is no
        # write-on-and-re-shut loop.
        r1, c1, r2, c2 = region
        inside = [(r, c) for r, c in want_open if r1 <= r <= r2 and c1 <= c <= c2]
        if inside:
            b.push(f"{len(inside)} of those cells lie inside the seal's own region "
                   '— a door cannot be part of the text that opens it.')
            return

    DRAFT.sync(draft, room)
    seals = draft.level.seals
    at = next((i for i, s in enumerate(seals)
               if (s.region, s.match, s.mode, s.scope, s.head, s.at)
               == (region, match, mode, scope, head, pin)), None)
    old = None if at is None else seals[at]

    def _widen(have, more) -> tuple:
        have = tuple(have)
        return have + tuple(x for x in more if x not in have)

    opens   = _widen(old.opens if old else (), want_open)
    unveils = _widen(old.unveils if old else (), want_unveil)
    fuels   = _widen(old.fuels if old else (), getattr(draft, '_pending_fuel', ()))
    new = Seal(region=region, match=match, mode=mode, scope=scope, opens=opens,
               unveils=unveils, head=head, at=pin,
               message=getattr(draft, '_pending_msg', ''), kind=kind, fuels=fuels)
    draft._pending_msg  = ''
    draft._pending_fuel = ()
    # A shape seal armed with the `text` stamp rides a SECOND exact-region seal:
    # the door wants the sign AND its page. Built and bolted atomically — if
    # either cannot stand, neither does.
    page = None
    if mode == 'shape' and getattr(draft, '_pending_shape_text', None):
        page_region, page_text = draft._pending_shape_text
        page = Seal(region=page_region, match=(page_text,), mode='exact',
                    scope='region', opens=opens, unveils=unveils)
        draft._pending_shape_text = None
    # A widened seal keeps its PLACE: `:final` names the others by position.
    before = list(seals)
    if old is None:
        seals.append(new)
    else:
        seals[at] = new
    if page is not None:
        seals.append(page)
    err = b.rebuild()
    if err:
        seals[:] = before
        b.push(f'Bolt refused — {err}')
        return

    said = f'Bolted: {len(opens)} cell(s) open while '
    if mode == 'gone':
        b.push(said + 'no ' + ' nor '.join(match) + ' stands.'
               + (f' {len(unveils)} carving(s) readable.' if unveils else ''))
    elif mode == 'shape':
        b.push(said + f'the {kind} sigil stands'
               + (' with its text as captured' if page is not None else '')
               + (f', {len(unveils)} carving(s) readable' if unveils else '')
               + (f', {len(fuels)} fuel cell(s)' if fuels else '') + '.')
    else:
        b.push(said + ('that region reads ' if region else 'some floor row reads ')
               + repr(match[0]) + ('' if mode == 'exact' else ' (anywhere in it)')
               + (f' — on {len(match)} distinct rows'
                  if len(match) > 1 and not region else '')
               + (f', first glyph at column {head}' if head >= 0 else '')
               + (f', pinned to column {pin}' if pin >= 0 else '')
               + (f', {len(unveils)} carving(s) readable' if unveils else '') + '.')


# ── Rooms, metadata, canvas ───────────────────────────────────────────────────

def _room(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """A level is a DESCENT: walk the exit of one room and the next begins. The
    forge shows ONE at a time — there is one cursor and one screen — so this is
    how an author moves between them, adds one, or drops one.

    ROOM, not "chamber": a chamber is part of one map joined to the rest by a
    hallway or a door, all inside a single grid. These are separate grids, and
    they are what `dungeon.rooms` has always held.

    Rooms are numbered from ONE here and from zero in the file (`then[0]` is the
    second room), because the author's count should be the one they can see."""
    draft = b.draft
    arg   = rcmd.partition(' ')[2].strip()
    total = len(draft.level.rooms)
    cur   = draft.room_index
    if rcmd.endswith('!') and not arg:            # drop the one on screen
        try:
            DRAFT.delete_room(draft, cur)
        except ValueError as exc:
            b.push(str(exc))
            return
        err = b.rebuild()
        b.push(f'Refused — {err}' if err else
               f'Room {cur + 1} removed — {len(draft.level.rooms)} left.')
    elif not arg or rcmd.endswith('?'):
        b.push(f'Room {cur + 1} of {total}. :room <n> to move, :room new to add'
               + (', :room! to remove this one' if cur else '') + '.')
    elif arg == 'new':
        DRAFT.sync(draft, b.room)                 # keep what is on screen
        try:
            new = DRAFT.add_room(draft)
        except ValueError as exc:
            b.push(str(exc))
            return
        draft.room_index = new
        err = b.rebuild()
        if err:
            draft.room_index = cur
            draft.level.then.pop()
            b.rebuild()
            b.push(f'Refused — {err}')
        else:
            b.push(f'Room {new + 1} of {len(draft.level.rooms)} — a blank room. The '
                   'one before it opens onto this.')
    elif arg.isdigit() and 1 <= int(arg) <= total:
        DRAFT.sync(draft, b.room)                 # before we leave the room
        draft.room_index = int(arg) - 1
        err = b.rebuild()
        if err:
            draft.room_index = cur
            b.rebuild()
            b.push(f'Refused — {err}')
        else:
            b.player.row, b.player.col = b.room.spawn_pos
            b.push(f'Room {draft.room_index + 1} of {total}.')
    else:
        b.push(f'No room {arg!r} — there {"is" if total == 1 else "are"} {total}.')


def _field(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """`:field value` sets, `:field?` asks, `:field!` clears — Vim's `:set opt=v`
    / `:set opt?` split, with the destructive form spelled out. A bare `:author`
    used to CLEAR, which meant a mistyped query silently threw away what it was
    asking about; it asks now."""
    head, _, value = cmd.partition(' ')
    name, value = head.rstrip('?!'), value.strip()
    level = b.draft.level
    read, write = G._FORGE_META[name]
    if head == name and not value and name in ('teaches', 'requires'):
        # …except these two, which hold a SET drawn from a list the game already
        # knows. A bare one opens that list as a multi-select, preloaded with
        # what is set: nobody remembers that the text-object tokens are spelled
        # `iw` and `a(`, and a field you cannot spell is a field that ships
        # empty. `:teaches?` is still the plain question.
        picked = G._pick_many(b.term, inner_w(b.term), b.term.height - 8,
                              f'{name} — space to toggle',
                              G._teachable_tokens(), read(level).split())
        if picked is None:
            b.push('')                            # backed out of the picker
        else:
            write(level, ' '.join(picked))
            b.push(f'{name}: {read(level) or "(none)"}'
                   + (f'   (:{name} {" ".join(picked)})' if picked else ''))
    elif head.endswith('!'):
        write(level, '')
        b.push(f'{name}: (cleared)')
    elif value and not head.endswith('?'):
        write(level, value)
        if name == 'name':
            # The chrome names the level, so a rename that does not reach it
            # leaves the author looking at the old title and doubting the
            # command took.
            b.dungeon.name = level.name
        b.push(f'{name}: {read(level)}')
    else:
        b.push(f'{name}={read(level) or "(unset)"}')


def _meta(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    lv = b.draft.level
    b.push(f'"{lv.name}" by {lv.author or "(nobody)"} — seed {lv.seed}')
    b.push(f'teaches {lv.teaches or "nothing"} · requires {lv.requires or "nothing"}'
           + (f' · stands in for {lv.alternate}' if lv.alternate else ''))
    b.push(f'{len(lv.fills)} fill(s) · tape: '
           + (f'{len(lv.solution)} chars' if lv.solution else 'not recorded'))


def _canvas(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """THE CANVAS IS A COMMAND. A draft opens on a big field of stone to carve
    into precisely because you cannot select a region larger than the room you
    are standing in — but a draft that opened small (or a level imported from
    one) had no way to grow, and an author was capped at a size they never chose.
    Cropping can be silent because it only ever takes stone off; growing cannot
    be, because nothing in a level says how much room its author still wants."""
    arg = cmd[len('canvas'):].strip().lower()
    if not arg or arg == '?':
        b.push(f'canvas {b.room.rows}x{b.room.cols}   (:canvas 40x120 to change it)')
        return
    m = re.fullmatch(r'(\d+)\s*[x, ]\s*(\d+)', arg)
    if not m:
        b.push('Usage:  :canvas <rows>x<cols>')
        return
    DRAFT.sync(b.draft, b.room)
    was = b.draft.level
    try:
        b.draft.level = LF.resize(was, int(m[1]), int(m[2]))
    except LF.LevelFormatError as exc:
        b.push(str(exc))
        return
    err = b.rebuild()
    if err:
        b.draft.level = was
        b.push(f'Canvas unchanged — {err}')
    else:
        b.push(f'Canvas {b.room.rows}x{b.room.cols}. The new ground is stone — carve '
               'it with :paint floor.')


# ── Playing it, proving it, sending it ────────────────────────────────────────

def _play(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """PLAYTEST. `:record` was the only way to walk your own level as a player,
    and it is the wrong tool for the job: every take that is not the definitive
    one still overwrites the tape you already had, so an author who just wanted
    to feel the room out had to either lose their solution or solve the level
    perfectly on every rehearsal.

    A rehearsal is a take with the recorder off: the same fresh build a player
    downloads, the same declared `requires` + `teaches` gate, the same untouched
    save file — and nothing written down at the end. Losing is allowed, and is in
    fact the information you came for."""
    draft = b.draft
    DRAFT.sync(draft, b.room)
    # Under the real budget when the level knows one, because "can it be done in
    # the budget" is most of the question. `:play!` is the roam: par None leaves
    # the budget generous, which is what a half-built level wants.
    report = None if cmd.endswith('!') else draft.report()
    par    = report.par if report is not None and report.ok else None
    # A rehearsal is where you first WALK the level, so it is where a
    # furniture-can't-be-worked problem finally bites — the forge never gates, so
    # a locked door with no `p`/`P` declared looks fine on the bench and only
    # fails when someone plays. The warning rides IN as the level's opening
    # banner, where the author is standing in the room it names — not as a line
    # back at the bench after they have already quit the run.
    notice = ' '.join(G._warn_display(w)
                      for w in (report.warnings[:2] if report is not None else ()))
    result = G.run_dungeon(b.term, b.level, {}, b.player_name,
                           _dungeon=draft.build(par=par), _known=draft.level.known,
                           _notice=notice or None,
                           _record={'tape': [], 'error': '', 'off': True,
                                    'rebuild': lambda s: draft.build(par=par, seed=s)})
    if result['won']:
        b.push(f'Playtest cleared — {result["stars"]} star'
               f'{"" if result["stars"] == 1 else "s"}'
               + (f' against par {par}.' if par else
                  ' (no budget — :play once there is a tape).'))
    else:
        b.push('Playtest ended without reaching the exit.'
               + (f' Budget was {report.budget}.' if par else ''))
    b.rebuild()


def _record(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """Record the tape by PLAYING the level, not by typing out the keys you think
    would solve it.

    The take deliberately does not run here, in the editor: an editor room has
    passable walls, no budget and no command gating, so a route recorded in it
    would be one no player could ever follow. It runs on a FRESH build of the
    level — the same one a player downloads — under the level's own declared
    `requires`+`teaches`, so a key the author forgot to declare is refused during
    the take rather than discovered by a stranger later."""
    draft = b.draft
    DRAFT.sync(draft, b.room)
    # `:e` during a take starts the take again, and deliberately on the level's
    # OWN seed: a tape holds the letters the author typed, so re-rolling the
    # fills mid-take would write down a route through words that no copy of the
    # level has. (A rehearsal has no such worry and does re-roll.)
    take   = {'tape': [], 'error': '', 'rebuild': lambda _s: draft.build()}
    result = G.run_dungeon(b.term, b.level, {}, b.player_name, _dungeon=draft.build(),
                           _known=draft.level.known, _record=take)
    if take['error']:
        b.push(f'Take discarded — {take["error"]}')
    elif not result['won']:
        b.push('Take discarded — that run never reached the exit.')
    else:
        draft.level.solution = ''.join(take['tape'])
        report = draft.report()
        if report.ok:
            b.push(f'Tape recorded — par {report.par}, budget {report.budget}.')
            for w in report.warnings[:2]:
                b.push(G._warn_display(w))
        else:
            # The take won on screen but will not replay. Almost always the level
            # moved under it (an edit since the last build), and the tape is
            # worth less than the warning, so say so and keep it for inspection.
            b.push(f'Take kept, but it does not replay: {report.errors[0]}')
    try:
        DRAFT.save(draft)
    except DRAFT.DraftNameCollision as exc:
        b.push(str(exc))
    b.rebuild()


def _check_or_publish(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    DRAFT.sync(b.draft, b.room)
    report = b.draft.report()
    for e in report.errors[:3]:
        b.push(e)
    for w in report.warnings[:2]:
        b.push(G._warn_display(w))
    if not report.ok:
        b.push('Not shippable yet.' if cmd == 'publish' else 'Not valid yet.')
    elif cmd == 'check':
        b.push(f'Valid — par {report.par}, budget {report.budget}.')
    else:
        try:
            dest = DRAFT.publish(b.draft)[0]
            DRAFT.save(b.draft)
        except DRAFT.DraftNameCollision as exc:
            b.push(str(exc))
        else:
            b.push(f'Published to {dest.name} — par {report.par}, budget '
                   f'{report.budget}. It is on the shelf.')


def _submit(b: Bench, cmd: str, rcmd: str, vrange: bool) -> None:
    """Same gate as `:publish` — the forge only opens for the admin, and the
    validator has to have replayed the tape to a win before anything leaves this
    machine. A level that does not validate is one a stranger cannot finish, and
    a pull request is a person's time."""
    DRAFT.sync(b.draft, b.room)
    level  = b.draft.level                        # after the sync, which replaces it
    report = b.draft.report()
    if not report.ok:
        for e in report.errors[:3]:
            b.push(e)
        b.push('Not shippable yet — nothing submitted.')
    elif not level.author.strip():
        # Never guessed from the save name. The byline goes in a public repo
        # under whatever the author wants to be called there, which is theirs to
        # decide and nobody else's to assume.
        b.push('Set a byline first: :author <name> — it is how you will be credited.')
    else:
        for w in report.warnings[:2]:
            b.push(G._warn_display(w))
        b.push(G.run_submit(b.term, inner_w(b.term), b.term.height - 8, level,
                            SUBMIT.submit_slug(level), report))


# ── Dispatch ──────────────────────────────────────────────────────────────────

# What a command needs before it exists at all: the editor open under the
# admin's name, a draft, or both. Out of its place it is not refused here, it is
# simply not one of ours, and the line goes on to the ordinary ex commands.
_EDITOR, _DRAFT, _BENCH = 'editor', 'draft', 'editor and draft'

#: name → (needs, marks it answers to, takes an argument, takes a range, handler).
_COMMANDS = {
    'rune':    (_EDITOR, '',   True,  False, _rune),
    'paint':   (_EDITOR, '?',  True,  True,  _paint),
    'entity':  (_EDITOR, '?!', True,  True,  _entity),
    'spawn':   (_BENCH,  '',   False, False, _spawn_or_exit),
    'exit':    (_BENCH,  '',   False, False, _spawn_or_exit),
    'fill':    (_BENCH,  '?!', True,  True,  _fill),
    'seal':    (_BENCH,  '?!', True,  True,  _seal),
    'gone':    (_BENCH,  '?!', True,  True,  _gone),
    'shape':   (_BENCH,  '?!', True,  True,  _shape),
    'final':   (_BENCH,  '?!', False, True,  _final),
    'on-open': (_BENCH,  '?',  True,  True,  _on_open),
    'fuel':    (_BENCH,  '?!', True,  True,  _fuel),
    'bolt':    (_BENCH,  '',   False, True,  _bolt),
    'room':    (_BENCH,  '?!', True,  True,  _room),
    'meta':    (_DRAFT,  '',   False, False, _meta),
    'canvas':  (_DRAFT,  '',   True,  False, _canvas),
    'play':    (_DRAFT,  '!',  False, False, _play),
    'record':  (_DRAFT,  '',   False, False, _record),
    'check':   (_DRAFT,  '',   False, False, _check_or_publish),
    'publish': (_DRAFT,  '',   False, False, _check_or_publish),
    'submit':  (_DRAFT,  '',   False, False, _submit),
}


def run(b: Bench, cmd: str, rcmd: str, vrange: bool) -> bool:
    """Run `cmd` if it is an authoring command. False means it was not one.

    `rcmd` is `cmd` without its `'<,'>`; `vrange` says there was one. A command
    that cannot take a range is not matched when it is given one, and the caller
    explains that."""
    head, _, arg = rcmd.partition(' ')
    name = head.rstrip('?!')
    if name in G._FORGE_META:
        needs, marks, takes_arg, takes_range, handler = _BENCH, '?!', True, False, _field
    elif name in _COMMANDS:
        needs, marks, takes_arg, takes_range, handler = _COMMANDS[name]
    else:
        return False
    if ((needs != _DRAFT and not b.editing)
            or (needs != _EDITOR and b.draft is None)
            or (needs == _EDITOR and b.player_name != 'admin')
            or (vrange and not takes_range)
            or (arg.strip() and not takes_arg)
            or (arg.strip() and head != name and handler is not _field)
            or head[len(name):] not in ('', *marks)
            or (vrange and rcmd == 'fill!')):     # bakes the one under the cursor
        return False
    handler(b, cmd, rcmd, vrange)
    return True
