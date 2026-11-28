# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLineEdit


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
        self.textEdited.connect(self._forward_edit)
        self.returnPressed.connect(lambda: self.tvKey.emit("DPAD_CENTER"))
        self.composing = False

    def _forward_edit(self, text):
        if text:
            self.clear()
            self.textCommitted.emit(text)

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
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            command = {
                Qt.Key.Key_Backspace: "DEL",
                Qt.Key.Key_Delete: "FORWARD_DEL",
                Qt.Key.Key_Left: "DPAD_LEFT",
                Qt.Key.Key_Right: "DPAD_RIGHT",
            }.get(event.key())
            if command:
                self.tvKey.emit(command)
                event.accept()
                return
        super().keyPressEvent(event)
