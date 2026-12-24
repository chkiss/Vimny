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

"""One undo history: what `u` can take back and what Ctrl-R can bring again.

The rules live here so that no command has to remember them:

- a new change ends the redo branch (`push`);
- a command that turns out to change nothing leaves no trace, redo included
  (`drop`), because Vim keeps redo through a yank or a refused cut.

What an entry CONTAINS is the caller's business. The game keeps two histories,
one for play (which refunds keystrokes) and one for the forge (which does not),
and `run_dungeon._checkpoint` is the one place that chooses between them.
"""


class History:
    __slots__ = ('undo', 'redo', '_ended')

    def __init__(self):
        self.undo: list = []
        self.redo: list = []
        self._ended: list = []      # the redo branch the last push ended

    def push(self, entry) -> None:
        """Record the state BEFORE a change."""
        self.undo.append(entry)
        self._ended, self.redo = self.redo, []

    def drop(self) -> None:
        """The change just recorded did not happen."""
        self.undo.pop()
        self.redo, self._ended = self._ended, []

    def clear(self) -> None:
        self.undo, self.redo, self._ended = [], [], []
