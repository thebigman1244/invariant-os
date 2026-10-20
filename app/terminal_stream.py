"""Bound untrusted terminal state before handing complete sequences to pyte."""
from __future__ import annotations

import unicodedata

import pyte

CONTROL_CHARS = 4096
CELL_CHARS = 32
SAVED_CURSORS = 64


class TerminalScreen(pyte.HistoryScreen):
    def report_device_status(self, mode):
        if mode == 6:
            # Origin mode can use the full screen without explicit margins.
            # pyte's default handler dereferences margins even when it is None.
            x, y = self.cursor.x + 1, self.cursor.y + 1
            if pyte.modes.DECOM in self.mode and self.margins is not None:
                y -= self.margins.top
            self.write_process_input(f'\x1b[{y};{x}R')
        else:
            super().report_device_status(mode)

    def save_cursor(self):
        # Repeated DECSC must not accumulate an unlimited host-side stack.
        super().save_cursor()
        del self.savepoints[:-SAVED_CURSORS]

    def draw(self, data):
        if data.isascii():
            super().draw(data)
            return
        start = 0
        for index, char in enumerate(data):
            if not unicodedata.combining(char):
                continue
            if index > start:
                super().draw(data[start:index])
            super().draw(char)
            # pyte can append combining marks to a cell, including after a
            # cursor movement or wrap. Bound the actual cell, not a text run.
            x, y = self.cursor.x, self.cursor.y
            if x:
                x -= 1
            elif y:
                x, y = self.columns - 1, y - 1
            else:
                start = index + 1
                continue
            cell = self.buffer[y][x]
            if len(cell.data) > CELL_CHARS:
                self.buffer[y][x] = cell._replace(data=cell.data[:CELL_CHARS])
            start = index + 1
        if start < len(data):
            super().draw(data[start:])


class TerminalStream(pyte.ByteStream):
    """Keep incomplete controls outside pyte's unbounded parser buffers.

    Oversized controls are discarded through their terminator, even across
    reads. DCS/SOS/PM/APC are unsupported and discarded. Complete malformed
    controls cannot leave the parser coroutine dead for subsequent output.
    """
    def __init__(self, screen):
        super().__init__(screen)
        self._state = 'text'
        self._control = []
        self._oversized = False

    def _start(self, char, state):
        self._state = state
        self._control = [char]
        self._oversized = False

    def _append(self, char):
        if self._oversized:
            return
        if len(self._control) >= CONTROL_CHARS:
            self._control.clear()
            self._oversized = True
        else:
            self._control.append(char)

    def _reset_parser(self):
        screen, utf8 = self.listener, self.use_utf8
        pyte.Stream.__init__(self, screen)
        self.use_utf8 = utf8

    def _finish(self, discard=False):
        if not discard and not self._oversized:
            sequence = ''.join(self._control)
            try:
                pyte.Stream.feed(self, sequence)
            except (ValueError, TypeError, IndexError, KeyError,
                    UnboundLocalError, OverflowError):
                # e.g. invalid erase modes, too many cursor parameters or
                # non-decimal Unicode digits. Reset only the parser, keeping
                # the visible screen and the selected input encoding.
                self._reset_parser()
            # pyte treats ESC followed by BEL inside OSC as payload, whereas
            # the framing gate ends the control at BEL. Never let a partial
            # underlying parser consume the next unbounded plain-text run.
            if not self._taking_plain_text:
                self._reset_parser()
        self._state = 'text'
        self._control.clear()
        self._oversized = False

    def finish(self):
        """End untrusted output before the terminal prints its exit status."""
        self._finish(discard=True)
        self._reset_parser()
        self.utf8_decoder.reset()

    def feed(self, data):
        text = (self.utf8_decoder.decode(data) if self.use_utf8
                else ''.join(map(chr, data)))
        plain = []
        for char in text:
            if self._state == 'text':
                if char in '\x1b\x9b\x9d\x90\x98\x9e\x9f':
                    if plain:
                        pyte.Stream.feed(self, ''.join(plain))
                        plain.clear()
                    state = {'\x1b': 'escape', '\x9b': 'csi',
                             '\x9d': 'osc'}.get(char, 'string')
                    self._start(char, state)
                else:
                    plain.append(char)
                continue

            state = self._state
            if state in ('escape', 'csi', 'extra') and char == '\x1b':
                self._start(char, 'escape')
                continue
            if state in ('escape', 'csi', 'extra') and char in '\x18\x1a':
                self._finish(discard=True)
                continue
            self._append(char)
            if state == 'escape':
                self._state = {'[': 'csi', ']': 'osc', '#': 'extra',
                               '%': 'extra', '(': 'extra', ')': 'extra',
                               'P': 'string', 'X': 'string',
                               '^': 'string', '_': 'string'}.get(char, 'text')
                if self._state == 'text':
                    self._finish()
            elif state == 'extra':
                self._finish()
            elif state == 'csi':
                if '@' <= char <= '~':
                    self._finish()
            elif state in ('osc', 'string', 'osc_escape', 'string_escape'):
                if char in '\x07\x9c\x18\x1a' or (
                        state.endswith('_escape') and char == '\\'):
                    self._finish(discard=state.startswith('string') or
                                 char in '\x18\x1a')
                elif char == '\x1b':
                    self._state = 'string_escape' if state.startswith('string') else 'osc_escape'
                else:
                    self._state = 'string' if state.startswith('string') else 'osc'
        if plain:
            pyte.Stream.feed(self, ''.join(plain))
