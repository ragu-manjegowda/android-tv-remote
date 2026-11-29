# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

"""Remote input transitions, independent of Qt focus and mouse capture."""

from enum import Enum, auto
from typing import NamedTuple


class InputState(Enum):
    DPAD = auto()
    POINTER = auto()
    CAPTURED = auto()
    TYPING = auto()
    TYPING_FROM_POINTER = auto()
    TYPING_FROM_CAPTURE = auto()

    @property
    def mode(self):
        if self is InputState.DPAD:
            return "dpad"
        if self in (InputState.POINTER, InputState.CAPTURED):
            return "pointer"
        return "typing"


class InputEvent(Enum):
    POINTER = auto()
    CAPTURE = auto()
    TYPE = auto()
    ESCAPE = auto()
    EDITOR_FOCUS = auto()
    FINISH_TYPING = auto()
    EDITOR_BLUR = auto()
    POINTER_BLUR = auto()
    POINTER_LOST = auto()
    WINDOW_DEACTIVATE = auto()
    RESET = auto()


class InputEffect(Enum):
    FOCUS_MODE = auto()
    TV_BACK = auto()


class Transition(NamedTuple):
    previous: InputState
    current: InputState
    effect: InputEffect | None = None


_TYPING = {
    InputState.DPAD: InputState.TYPING,
    InputState.POINTER: InputState.TYPING_FROM_POINTER,
    InputState.CAPTURED: InputState.TYPING_FROM_CAPTURE,
}
_RESUME = {typing: origin for origin, typing in _TYPING.items()}
_LEAVE_POINTER = dict.fromkeys(
    (InputState.POINTER, InputState.CAPTURED), InputState.DPAD
)
_RELEASE_CAPTURE = _LEAVE_POINTER | dict.fromkeys(_RESUME, InputState.TYPING)
_TRANSITIONS = {
    InputEvent.TYPE: _TYPING,
    InputEvent.EDITOR_FOCUS: _TYPING,
    InputEvent.ESCAPE: _LEAVE_POINTER | _RESUME,
    InputEvent.FINISH_TYPING: _RESUME,
    InputEvent.POINTER: dict.fromkeys((InputState.DPAD, *_RESUME), InputState.POINTER),
    InputEvent.CAPTURE: dict.fromkeys(InputState, InputState.CAPTURED),
    InputEvent.EDITOR_BLUR: dict.fromkeys(_RESUME, InputState.DPAD),
    InputEvent.POINTER_BLUR: _LEAVE_POINTER,
    InputEvent.POINTER_LOST: _RELEASE_CAPTURE,
    InputEvent.WINDOW_DEACTIVATE: _RELEASE_CAPTURE,
    InputEvent.RESET: dict.fromkeys(InputState, InputState.DPAD),
}
_FOCUS_REQUESTS = {
    InputEvent.POINTER,
    InputEvent.CAPTURE,
    InputEvent.TYPE,
    InputEvent.ESCAPE,
    InputEvent.FINISH_TYPING,
}


class InputSession:
    """Unlisted transitions are no-ops, including focus notifications during a mode switch."""

    def __init__(self):
        self._state = InputState.DPAD

    @property
    def state(self):
        return self._state

    def dispatch(self, event):
        previous = self._state
        self._state = _TRANSITIONS[event].get(previous, previous)
        if event is InputEvent.ESCAPE and previous is InputState.DPAD:
            return Transition(previous, self.state, InputEffect.TV_BACK)
        if event in _FOCUS_REQUESTS and self.state is not previous:
            return Transition(previous, self.state, InputEffect.FOCUS_MODE)
        return Transition(previous, self.state)
