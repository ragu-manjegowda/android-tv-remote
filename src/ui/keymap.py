# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import logging

from PyQt6.QtCore import QKeyCombination, Qt
from PyQt6.QtGui import QKeySequence

logger = logging.getLogger(__name__)

DIRECTIONS = {
    "left": ("DPAD_LEFT", -1, 0),
    "down": ("DPAD_DOWN", 0, 1),
    "up": ("DPAD_UP", 0, -1),
    "right": ("DPAD_RIGHT", 1, 0),
}

_GROUPS = (
    (("help",), "Show or hide shortcuts"),
    (("pointer",), "Enter pointer control"),
    (tuple(DIRECTIONS), "D-pad or pointer: left, down, up, right"),
    (tuple(f"fast_{name}" for name in DIRECTIONS), "Pointer: move 4× farther"),
    (("media_play_pause",), "D-pad: play / pause"),
    (("click",), "Pointer: left click"),
    (("scroll_up",), "Pointer: scroll up"),
    (("scroll_down",), "Pointer: scroll down"),
    (("type",), "D-pad or pointer: type into the focused TV field"),
    (
        ("escape",),
        "Typing: return to previous mode; pointer: leave; D-pad: TV Back",
    ),
    (("back",), "D-pad or pointer: TV Back"),
    (("home",), "D-pad: TV Home"),
    (("page_up",), "D-pad: CH + (page up)"),
    (("page_down",), "D-pad: CH − (page down)"),
    (("search",), "D-pad: TV Search"),
    (("bookmark",), "D-pad: bookmark / favourite (if the TV app supports it)"),
    (("fullscreen",), "D-pad: toggle TV app fullscreen (Android 16+)"),
    (("volume_down", "volume_up"), "Volume down / up"),
    (("volume_mute",), "Toggle mute"),
    (
        tuple(f"dpad_{name}" for name in DIRECTIONS),
        "D-pad: left, down, up, right",
    ),
    (("dpad_center",), "D-pad: TV OK"),
    (("enter",), "Pointer: send Android Enter"),
)


def _modes(action):
    if action in (
        "click",
        "enter",
        "scroll_up",
        "scroll_down",
    ) or action.startswith("fast_"):
        return ("pointer",)
    if action in (
        "bookmark",
        "dpad_center",
        "fullscreen",
        "home",
        "media_play_pause",
        "page_up",
        "page_down",
        "search",
    ):
        return ("dpad",)
    if action == "escape":
        return ("dpad", "pointer", "typing")
    return ("dpad", "pointer")


class Keymap:
    def __init__(self, config):
        defaults = config.DEFAULT_CONFIG["keymaps"]
        bindings = config.get("keymaps")
        if not isinstance(bindings, dict):
            logger.warning(
                "Expected a keymaps object in %s; using defaults",
                config.CONFIG_FILE,
            )
            bindings = defaults
        self.keys = {action: [] for action in defaults}
        self._lookup = {"dpad": {}, "pointer": {}, "typing": {}}
        ordered = {"escape": defaults["escape"]} | bindings
        for action, chords in ordered.items():
            if action not in defaults:
                logger.warning("Ignoring unknown keymap action %r", action)
                continue
            if not isinstance(chords, list):
                logger.warning("Keymap %s must be a list of keys", action)
                chords = []
            for chord in chords:
                self._bind(action, chord)
            if action == "escape" and not self.keys[action]:
                logger.warning(
                    "An exit key is required; using the default escape bindings"
                )
                for chord in defaults[action]:
                    self._bind(action, chord)

    def _bind(self, action, chord):
        portable = QKeySequence.SequenceFormat.PortableText
        sequence = (
            QKeySequence.fromString(chord, portable)
            if isinstance(chord, str)
            else QKeySequence()
        )
        if sequence.count() != 1 or sequence[0].key() in (
            Qt.Key.Key_unknown,
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_AltGr,
        ):
            logger.warning("Ignoring invalid single shortcut %r for %s", chord, action)
            return
        code = sequence[0].toCombined()
        modes = _modes(action)
        for mode in modes:
            previous = self._lookup[mode].get(code)
            if previous is not None and previous != action:
                logger.warning(
                    "Ignoring %r for %s: already bound to %s in %s mode",
                    chord,
                    action,
                    previous,
                    mode,
                )
                return
        for mode in modes:
            self._lookup[mode][code] = action
        name = sequence.toString(portable)
        if name not in self.keys[action]:
            self.keys[action].append(name)

    def help_rows(self):
        for group, description in _GROUPS:
            if any(self.keys[action] for action in group):
                yield (
                    " · ".join(
                        " / ".join(self.keys[action]) or "—" for action in group
                    ),
                    description,
                )

    def action(self, event, mode):
        lookup = self._lookup[mode]
        combination = event.keyCombination()
        match = lookup.get(combination.toCombined())
        if match:
            return match
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if modifiers != event.modifiers():
            return lookup.get(
                QKeyCombination(modifiers, combination.key()).toCombined()
            )
        if modifiers in (
            Qt.KeyboardModifier.NoModifier,
            Qt.KeyboardModifier.ShiftModifier,
        ):
            text = event.text()
            if (
                len(text) == 1
                and text.isprintable()
                and not text.isalnum()
                and not text.isspace()
            ):
                return lookup.get(ord(text))
        return None
