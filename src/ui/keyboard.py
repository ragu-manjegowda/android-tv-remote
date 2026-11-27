from PyQt6.QtCore import QKeyCombination, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QLineEdit

DIRECTIONS = {
    "H": ("DPAD_LEFT", -1, 0),
    "J": ("DPAD_DOWN", 0, 1),
    "K": ("DPAD_UP", 0, -1),
    "L": ("DPAD_RIGHT", 1, 0),
}

SHORTCUT_ROWS = (
    ({"?": "help", "F1": "help"}, "Show or hide shortcuts"),
    ({"Shift+M": "pointer", "F2": "pointer"}, "Enter pointer control"),
    (
        {key: key for key in DIRECTIONS},
        "D-pad or pointer: left, down, up, right",
    ),
    (
        {f"Shift+{key}": f"fast-{key}" for key in DIRECTIONS},
        "Pointer: move 4× farther",
    ),
    ({"Space": "click"}, "Pointer: left click"),
    ({"I": "type"}, "Type or paste into the TV’s focused field"),
    ({"Esc": "escape"}, "Leave pointer or typing mode; otherwise TV Back"),
    ({"Ctrl+H": "VOLUME_DOWN", "Ctrl+J": "VOLUME_UP"}, "Volume down / up"),
    ({"Ctrl+M": "VOLUME_MUTE"}, "Toggle mute"),
    (
        {
            "Left": "DPAD_LEFT",
            "Down": "DPAD_DOWN",
            "Up": "DPAD_UP",
            "Right": "DPAD_RIGHT",
        },
        "D-pad",
    ),
    ({"Enter": "DPAD_CENTER", "Return": "DPAD_CENTER"}, "TV OK"),
    (
        {"Home": "HOME", "Menu": "SETTINGS", "Backspace": "DEL"},
        "TV Home / Settings / Delete",
    ),
    ({"PgUp": "VOLUME_UP", "PgDown": "VOLUME_DOWN"}, "Volume up / down"),
    (
        {"Pause": "MEDIA_PLAY_PAUSE", "Media Play": "MEDIA_PLAY_PAUSE"},
        "Play or pause",
    ),
    (
        {
            "Media Previous": "MEDIA_PREVIOUS",
            "Media Next": "MEDIA_NEXT",
            "Media Stop": "MEDIA_STOP",
        },
        "Previous / next / stop",
    ),
    ({"Alt+F4": "POWER"}, "TV power (if not reserved by the desktop)"),
)

_ACTIONS = {
    QKeySequence(chord)[0].toCombined(): action
    for bindings, description in SHORTCUT_ROWS
    for chord, action in bindings.items()
}


def shortcut_action(event):
    modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    if modifiers in (
        Qt.KeyboardModifier.NoModifier,
        Qt.KeyboardModifier.ShiftModifier,
    ):
        if event.key() == Qt.Key.Key_Question or event.text() == "?":
            return "help"
    return _ACTIONS.get(
        QKeyCombination(modifiers, event.keyCombination().key()).toCombined()
    )


class TVKeyboard(QLineEdit):
    """Forward committed input, not key positions or a copy of the TV's field."""

    textCommitted = pyqtSignal(str)
    tvKey = pyqtSignal(str)
    finishedTyping = pyqtSignal()

    def __init__(self):
        super().__init__()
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
        if not self.composing and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if event.key() == Qt.Key.Key_Escape:
                if not event.isAutoRepeat():
                    self.finishedTyping.emit()
                event.accept()
                return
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
