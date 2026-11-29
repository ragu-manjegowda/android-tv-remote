# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

from PyQt6.QtCore import QSignalBlocker, Qt, QTextBoundaryFinder, pyqtSignal
from PyQt6.QtWidgets import QLineEdit

_EDIT_KEYS = {
    Qt.Key.Key_Backspace: "DEL",
    Qt.Key.Key_Delete: "FORWARD_DEL",
    Qt.Key.Key_Left: "DPAD_LEFT",
    Qt.Key.Key_Right: "DPAD_RIGHT",
}


def _caret_steps(text):
    if text.isascii():
        return len(text)
    boundaries = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType.Grapheme, text)
    return sum(1 for _ in iter(boundaries.toNextBoundary, -1))


class TVKeyboard(QLineEdit):
    """Forward committed input, not key positions or a copy of the TV's field."""

    textCommitted = pyqtSignal(str)
    tvKey = pyqtSignal(str)
    finishedTyping = pyqtSignal()

    def __init__(self, keymap):
        super().__init__()
        self.keymap = keymap
        self.setAccessibleName("Keyboard input")
        self.setPlaceholderText("Type or paste directly to the TV…")
        self._sent = ""
        self._caret = 0
        self.textEdited.connect(self._forward_edit)
        self.cursorPositionChanged.connect(self._forward_cursor)
        self.composing = False

    def reset_echo(self):
        self._sent = ""
        self._caret = 0
        self.setText("")

    def submit(self):
        self.tvKey.emit("ENTER")
        self.reset_echo()

    def _cursor_index(self, text):
        """Qt counts UTF-16 units; Python indexes Unicode code points."""
        position = self.cursorPosition()
        if text.isascii():
            return position
        return len(
            text.encode("utf-16-le")[: 2 * position].decode("utf-16-le", "ignore")
        )

    def _move_to(self, position):
        key = "DPAD_LEFT" if position < self._caret else "DPAD_RIGHT"
        start, end = sorted((position, self._caret))
        for _ in range(_caret_steps(self._sent[start:end])):
            self.tvKey.emit(key)
        self._caret = position

    def _forward_cursor(self):
        if self.text() == self._sent:
            self._move_to(self._cursor_index(self._sent))

    def _forward_edit(self, text):
        """Forward only the changed span, anchored at Qt's post-edit caret."""
        previous = self._sent
        cursor = self._cursor_index(text)
        old_end, new_end = len(previous), len(text)
        while (
            new_end > cursor and old_end and previous[old_end - 1] == text[new_end - 1]
        ):
            old_end -= 1
            new_end -= 1
        start = old_end if text.startswith(previous) and old_end <= new_end else 0
        while start < min(old_end, new_end) and previous[start] == text[start]:
            start += 1
        self._move_to(max(start, min(self._caret, old_end)))
        for _ in range(_caret_steps(previous[start : self._caret])):
            self.tvKey.emit("DEL")
        for _ in range(_caret_steps(previous[self._caret : old_end])):
            self.tvKey.emit("FORWARD_DEL")
        if start < new_end:
            self.textCommitted.emit(text[start:new_end])
        self._sent = text
        self._caret = new_end
        self._move_to(cursor)

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.composing = False

    def keyPressEvent(self, event):
        if self.composing:
            return super().keyPressEvent(event)
        if self.keymap.action(event, "typing") == "escape":
            if not event.isAutoRepeat():
                self.finishedTyping.emit()
            event.accept()
            return
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if event.key() == Qt.Key.Key_V and modifiers == (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        ):
            self.paste()
            event.accept()
            return
        if modifiers == Qt.KeyboardModifier.NoModifier:
            if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                if not event.isAutoRepeat():
                    self.submit()
                event.accept()
                return
            command = _EDIT_KEYS.get(event.key())
            if command and not self.hasSelectedText():
                if (command == "DPAD_LEFT" and self._caret == 0) or (
                    command == "DPAD_RIGHT" and self._caret == len(self._sent)
                ):
                    self.reset_echo()
                else:
                    with QSignalBlocker(self):
                        super().keyPressEvent(event)
                    self._sent = self.text()
                    self._caret = self._cursor_index(self._sent)
                self.tvKey.emit(command)
                event.accept()
                return
        super().keyPressEvent(event)
