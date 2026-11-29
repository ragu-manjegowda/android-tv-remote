# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import unittest

from android_tv_remote.ui.input_state import (
    InputEffect,
    InputEvent,
    InputSession,
    InputState,
)


class TestInputState(unittest.TestCase):
    paths = {
        InputState.DPAD: (),
        InputState.POINTER: (InputEvent.POINTER,),
        InputState.CAPTURED: (InputEvent.CAPTURE,),
        InputState.TYPING: (InputEvent.TYPE,),
        InputState.TYPING_FROM_POINTER: (InputEvent.POINTER, InputEvent.TYPE),
        InputState.TYPING_FROM_CAPTURE: (InputEvent.CAPTURE, InputEvent.TYPE),
    }

    def session_at(self, state):
        session = InputSession()
        for event in self.paths[state]:
            session.dispatch(event)
        self.assertIs(session.state, state)
        return session

    def test_typing_round_trip_ignores_duplicate_and_outgoing_focus_events(
        self,
    ):
        for origin in (
            InputState.DPAD,
            InputState.POINTER,
            InputState.CAPTURED,
        ):
            with self.subTest(origin=origin):
                session = self.session_at(origin)
                typing = session.dispatch(InputEvent.TYPE).current
                for event in (
                    InputEvent.POINTER_BLUR,
                    InputEvent.EDITOR_FOCUS,
                    InputEvent.TYPE,
                ):
                    self.assertIsNone(session.dispatch(event).effect)
                    self.assertIs(session.state, typing)
                resume = session.dispatch(InputEvent.FINISH_TYPING)
                self.assertIs(resume.current, origin)
                self.assertIs(resume.effect, InputEffect.FOCUS_MODE)
                self.assertIsNone(session.dispatch(InputEvent.EDITOR_BLUR).effect)
                self.assertIsNone(session.dispatch(InputEvent.FINISH_TYPING).effect)
                self.assertIs(session.state, origin)

    def test_cancellation_never_focuses_a_widget_or_sends_back(self):
        for state in InputState:
            for event in (
                InputEvent.RESET,
                InputEvent.POINTER_LOST,
                InputEvent.WINDOW_DEACTIVATE,
            ):
                with self.subTest(state=state, event=event):
                    session = self.session_at(state)
                    transition = session.dispatch(event)
                    expected = (
                        InputState.TYPING
                        if state.mode == "typing" and event is not InputEvent.RESET
                        else InputState.DPAD
                    )
                    self.assertIs(transition.current, expected)
                    self.assertIsNone(transition.effect)
                    finish = session.dispatch(InputEvent.FINISH_TYPING)
                    self.assertIs(finish.current, InputState.DPAD)

    def test_only_an_explicit_dpad_escape_sends_tv_back(self):
        for state in InputState:
            for event in InputEvent:
                with self.subTest(state=state, event=event):
                    transition = self.session_at(state).dispatch(event)
                    self.assertEqual(
                        transition.effect is InputEffect.TV_BACK,
                        (state, event) == (InputState.DPAD, InputEvent.ESCAPE),
                    )
