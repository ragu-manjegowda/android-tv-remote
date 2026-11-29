# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import asyncio
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, call, patch

from android_tv_remote.core.config import Config
from android_tv_remote.ui.app import AndroidTVRemoteApp
from android_tv_remote.ui.keymap import Keymap
from android_tv_remote.ui.surfaces import (
    DeviceDelegate,
    Surface,
    create_application,
)
from android_tv_remote.ui.theme import (
    follow_solarized_variant,
    solarized_stylesheet,
    surface_palette,
)
from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QFocusEvent,
    QInputMethodEvent,
    QKeyEvent,
    QMouseEvent,
    QPalette,
    QWheelEvent,
)
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton


class FakeMouse(QObject):
    ready = pyqtSignal()
    failed = pyqtSignal(str)
    pairingNeeded = pyqtSignal()
    pinRequested = pyqtSignal()

    def __init__(self, keys_dir, parent):
        super().__init__(parent)
        self.host = "192.0.2.1"
        self.record = Mock()
        self.record.is_file.return_value = True
        self.start = Mock()
        self.close = Mock(return_value=None)
        self.report = Mock()
        self.request_pairing = Mock()
        self.submit_pin = Mock()


class RemoteUiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sys.platform.startswith("linux") and not (
            os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
        ):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        if os.getenv("QT_QPA_PLATFORM") == "offscreen":
            os.environ.setdefault("QT_QPA_PLATFORMTHEME", "generic")
        with patch.dict(os.environ, QT_SOLARIZED_THEME="auto"):
            cls.app = QApplication.instance() or create_application()

    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(
            patch.multiple(
                Config,
                CONFIG_DIR=directory,
                CONFIG_FILE=directory / "config.json",
                KEYS_DIR=directory / "keys",
            )
        )
        self.config = Config()
        self.enterContext(patch("android_tv_remote.ui.app.cfg", self.config))
        for target in (
            "android_tv_remote.ui.app.DeviceDiscovery",
            "android_tv_remote.ui.app.AndroidTVRemoteApp.auto_connect_startup",
        ):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        mouse_patch = patch("android_tv_remote.ui.app.ShieldMouse", FakeMouse)
        mouse_patch.start()
        self.addCleanup(mouse_patch.stop)
        self.open_window()

    def open_window(self):
        self.window = AndroidTVRemoteApp()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)
        self.addCleanup(self.window._disconnect_trackpad)
        self.pad = self.window.trackpad
        self.controller = self.window.tv_controller
        self.controller.ip_address = "192.0.2.1"
        self.controller.is_connected = True
        self.controller.send_key = Mock()
        self.window.show()
        self.window.handle_connected()
        self.mouse = self.window.pointer_client
        self.mouse.ready.emit()
        self.app.processEvents()

    def move(self, point, buttons=Qt.MouseButton.NoButton):
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(point),
            QPointF(self.pad.mapToGlobal(point)),
            Qt.MouseButton.NoButton,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(self.pad, event)


class TestRemoteInput(RemoteUiCase):
    def focus_remote(self):
        self.window.activateWindow()
        self.window.remote_scroll.setFocus()
        self.app.processEvents()

    def press(self, key, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(self.window.focusWidget(), key, modifiers)

    def repeat(self, key, modifiers=Qt.KeyboardModifier.NoModifier):
        event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers, "", True, 1)
        QApplication.sendEvent(self.window.focusWidget(), event)

    def test_space_uses_focused_mode_once_per_press(self):
        self.focus_remote()
        keys = Qt.Key
        self.controller.send_text = Mock()
        self.window.findChild(QPushButton, "btn_center").setFocus()
        self.press(keys.Key_Space)
        self.repeat(keys.Key_Space)
        self.press(keys.Key_Space)
        self.press(keys.Key_F2)
        self.press(keys.Key_Space)
        self.repeat(keys.Key_Space)
        self.press(keys.Key_Escape)
        self.press(keys.Key_I)
        self.press(keys.Key_Space)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [call("MEDIA_PLAY_PAUSE")] * 2,
        )
        self.assertEqual(
            self.mouse.report.call_args_list,
            [call(1, 0, 0, 0), call(0, 0, 0, 0)],
        )
        self.controller.send_text.assert_called_once_with(" ")

    def test_backspace_sends_back_in_dpad_and_pointer_but_edits_while_typing(
        self,
    ):
        self.focus_remote()
        keys = Qt.Key
        self.press(keys.Key_Backspace)
        self.repeat(keys.Key_Backspace)
        self.controller.send_key.assert_called_once_with("BACK")
        self.controller.send_key.reset_mock()

        self.press(keys.Key_F2)
        self.press(keys.Key_Backspace)
        self.repeat(keys.Key_Backspace)
        self.assertTrue(self.pad.pointer_active)
        self.assertFalse(self.pad.captured)
        self.controller.send_key.assert_called_once_with("BACK")
        self.controller.send_key.reset_mock()

        self.press(keys.Key_I)
        self.press(keys.Key_Backspace)
        self.assertTrue(self.window.txt_input.hasFocus())
        self.controller.send_key.assert_called_once_with("DEL")

    def test_backspace_sends_back_without_releasing_mouse_capture(self):
        if not self.pad.can_capture:
            self.skipTest("Run under X11 or Xvfb to test pointer capture")
        self.focus_remote()
        QTest.mouseClick(
            self.pad, Qt.MouseButton.LeftButton, pos=self.pad.rect().center()
        )
        self.press(Qt.Key.Key_Backspace)
        self.repeat(Qt.Key.Key_Backspace)
        self.controller.send_key.assert_called_once_with("BACK")
        self.assertTrue(self.pad.captured)
        self.assertIs(self.pad.mouseGrabber(), self.pad)

    def test_home_sends_tv_home_once_only_in_dpad_mode(self):
        self.focus_remote()
        keys = Qt.Key
        self.press(keys.Key_Home)
        self.repeat(keys.Key_Home)
        self.controller.send_key.assert_called_once_with("HOME")
        self.controller.send_key.reset_mock()

        self.press(keys.Key_F2)
        self.assertTrue(self.pad.pointer_active)
        self.press(keys.Key_Home)
        self.press(keys.Key_Escape)
        self.press(keys.Key_I)
        self.assertTrue(self.window.txt_input.hasFocus())
        self.press(keys.Key_Home)
        self.controller.send_key.assert_not_called()

    def test_paging_scrolling_and_search_follow_input_mode(self):
        self.focus_remote()
        self.controller.send_text = Mock()
        keys = Qt.Key
        modifiers = Qt.KeyboardModifier
        chords = (
            (keys.Key_B, modifiers.ControlModifier),
            (keys.Key_PageUp, modifiers.NoModifier),
            (keys.Key_F, modifiers.ControlModifier),
            (keys.Key_PageDown, modifiers.NoModifier),
            (keys.Key_Slash, modifiers.NoModifier),
        )
        for key, modifier in chords:
            self.press(key, modifier)
        self.repeat(keys.Key_Slash)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [call("PAGE_UP")] * 2 + [call("PAGE_DOWN")] * 2 + [call("SEARCH")],
        )
        self.mouse.report.assert_not_called()
        self.controller.send_key.reset_mock()

        self.press(keys.Key_F2)
        for key, modifier in chords:
            self.press(key, modifier)
        self.assertTrue(self.pad.pointer_active)
        self.repeat(keys.Key_B, modifiers.ControlModifier)
        self.repeat(keys.Key_F, modifiers.ControlModifier)
        self.assertEqual(
            self.mouse.report.call_args_list,
            [call(0, 0, 0, 1), call(0, 0, 0, -1)] * 2,
        )
        self.mouse.report.reset_mock()
        self.press(keys.Key_Escape)
        self.press(keys.Key_I)
        for key, modifier in chords:
            self.press(key, modifier)
        self.mouse.report.assert_not_called()
        self.controller.send_key.assert_not_called()
        self.controller.send_text.assert_called_once_with("/")

    def test_bookmark_and_fullscreen_only_fire_once_in_dpad_mode(self):
        self.focus_remote()
        self.controller.send_text = Mock()
        keys = Qt.Key

        def shifted_star(repeat=False):
            event = QKeyEvent(
                QEvent.Type.KeyPress,
                keys.Key_8,
                Qt.KeyboardModifier.ShiftModifier,
                "*",
                repeat,
            )
            QApplication.sendEvent(self.window.focusWidget(), event)

        shifted_star()
        shifted_star(repeat=True)
        self.press(keys.Key_F)
        self.repeat(keys.Key_F)
        self.press(keys.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [call("BOOKMARK"), call("FULLSCREEN"), call("PAGE_DOWN")],
        )
        self.controller.send_key.reset_mock()

        self.press(keys.Key_F2)
        shifted_star()
        self.press(keys.Key_F)
        self.assertTrue(self.pad.pointer_active)
        self.press(keys.Key_Escape)
        self.press(keys.Key_I)
        shifted_star()
        self.press(keys.Key_F)
        self.controller.send_key.assert_not_called()
        self.assertEqual(
            self.controller.send_text.call_args_list, [call("*"), call("f")]
        )

    def test_custom_keymaps_drive_actions_help_and_typing_exit(self):
        self.window.hide()
        self.config.set(
            "keymaps",
            self.config.get("keymaps")
            | {
                "media_play_pause": ["P"],
                "click": ["C"],
                "scroll_up": ["U"],
                "scroll_down": [],
                "help": ["F6"],
                "left": ["A"],
                "escape": ["F8"],
                "volume_mute": [],
            },
        )
        self.open_window()
        self.focus_remote()
        keys = Qt.Key
        self.press(keys.Key_P)
        self.press(keys.Key_A)
        self.press(keys.Key_H)
        self.press(keys.Key_M)
        self.press(keys.Key_F2)
        self.press(keys.Key_P)
        self.press(keys.Key_A)
        self.press(keys.Key_C)
        self.press(keys.Key_U)
        self.press(keys.Key_B, Qt.KeyboardModifier.ControlModifier)
        self.press(keys.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.press(keys.Key_F8)
        self.press(keys.Key_I)
        self.press(keys.Key_Escape)
        self.assertTrue(self.window.txt_input.hasFocus())
        self.press(keys.Key_F8)
        self.assertFalse(self.window.txt_input.hasFocus())
        self.press(keys.Key_Question)
        self.assertFalse(self.window.shortcuts_body.isVisible())
        self.press(keys.Key_F1)
        self.assertFalse(self.window.shortcuts_body.isVisible())
        self.press(keys.Key_F6)
        self.assertTrue(self.window.shortcuts_body.isVisible())
        labels = [
            label.text() for label in self.window.shortcuts_body.findChildren(QLabel)
        ]
        self.assertIn("P", labels)
        self.assertIn("C", labels)
        self.assertIn("U", labels)
        self.assertNotIn("Pointer: scroll down", labels)
        self.assertIn("U to scroll", self.pad.pointer_hint)
        self.assertNotIn("Toggle mute", labels)
        self.assertIn("F6", self.window.shortcuts_toggle.text())
        self.assertIn("F8", self.pad.capture_hint)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [call("MEDIA_PLAY_PAUSE"), call("DPAD_LEFT")],
        )
        self.assertEqual(
            self.mouse.report.call_args_list,
            [
                call(0, -12, 0, 0),
                call(1, 0, 0, 0),
                call(0, 0, 0, 0),
                call(0, 0, 0, 1),
            ],
        )

    def test_invalid_keymaps_do_not_overwrite_edits(self):
        defaults = Config.DEFAULT_CONFIG["keymaps"]
        for override, action, expected in (
            ({"typo": []}, "help", ["?", "F1"]),
            ({"help": "F1"}, "help", []),
            ({"left": ["not a key", "A"]}, "left", ["A"]),
            ({"help": ["F1, F2"]}, "help", []),
            ({"escape": []}, "escape", ["Esc", "Ctrl+["]),
            ({"volume_up": ["ctrl+k"]}, "volume_up", []),
        ):
            with self.subTest(override=override):
                invalid = defaults | {"type": ["T"]} | override
                self.config.set("keymaps", invalid)
                with self.assertLogs("android_tv_remote.ui.keymap", level="WARNING"):
                    keymap = Keymap(self.config)
                self.assertEqual(keymap.keys[action], expected)
                self.assertEqual(keymap.keys["type"], ["T"])
                self.assertEqual(Config().get("keymaps"), invalid)

    def test_existing_shortcut_wins_over_new_default_after_upgrade(self):
        self.config.set("keymaps", {"volume_mute": ["Space"]})
        migrated = Config()
        with self.assertLogs("android_tv_remote.ui.keymap", level="WARNING"):
            keymap = Keymap(migrated)
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Space,
            Qt.KeyboardModifier.NoModifier,
        )
        self.assertEqual(keymap.action(event, "dpad"), "volume_mute")
        self.assertEqual(keymap.action(event, "pointer"), "volume_mute")
        self.assertEqual(keymap.keys["media_play_pause"], [])
        self.assertEqual(keymap.keys["click"], [])
        self.assertEqual(Config().get("keymaps")["volume_mute"], ["Space"])

    def test_navigation_volume_and_unmapped_keys(self):
        self.focus_remote()
        self.controller.send_text = Mock()
        self.window.findChild(QPushButton, "btn_center").setFocus()
        keys = Qt.Key
        for key in (
            keys.Key_H,
            keys.Key_J,
            keys.Key_K,
            keys.Key_L,
            keys.Key_Left,
            keys.Key_Return,
        ):
            self.press(key)
        control = Qt.KeyboardModifier.ControlModifier
        for key in (keys.Key_H, keys.Key_J, keys.Key_K, keys.Key_L):
            self.press(key, control)
        self.press(keys.Key_M, Qt.KeyboardModifier.ShiftModifier)
        self.assertFalse(self.pad.pointer_active)
        self.press(keys.Key_M)
        self.repeat(keys.Key_M)
        self.press(keys.Key_X)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [
                call("DPAD_LEFT"),
                call("DPAD_DOWN"),
                call("DPAD_UP"),
                call("DPAD_RIGHT"),
                call("DPAD_LEFT"),
                call("DPAD_CENTER"),
                call("VOLUME_UP"),
                call("VOLUME_DOWN"),
                call("VOLUME_MUTE"),
            ],
        )
        self.controller.send_text.assert_not_called()
        self.mouse.report.assert_not_called()

    def test_pointer_aliases_steps_repeat_click_and_exit(self):
        self.focus_remote()
        keys = Qt.Key
        shift = Qt.KeyboardModifier.ShiftModifier
        for key, modifiers in (
            (keys.Key_M, Qt.KeyboardModifier.ControlModifier),
            (keys.Key_F2, Qt.KeyboardModifier.NoModifier),
        ):
            with self.subTest(key=key):
                self.mouse.report.reset_mock()
                self.press(key, modifiers)
                self.assertTrue(self.pad.pointer_active)
                self.assertFalse(self.pad.captured)
                self.assertEqual(self.window.input_mode.text(), "Pointer mode")
                for direction in (
                    keys.Key_H,
                    keys.Key_J,
                    keys.Key_K,
                    keys.Key_L,
                ):
                    self.press(direction)
                    self.repeat(direction, shift)
                self.press(keys.Key_Space)
                self.repeat(keys.Key_Space)
                self.press(keys.Key_Left)
                self.press(keys.Key_Escape)
                self.repeat(keys.Key_Escape)
                self.assertFalse(self.pad.pointer_active)
                self.assertEqual(self.window.input_mode.text(), "D-pad mode")
                self.assertEqual(
                    self.mouse.report.call_args_list,
                    [
                        call(0, -12, 0, 0),
                        call(0, -48, 0, 0),
                        call(0, 0, 12, 0),
                        call(0, 0, 48, 0),
                        call(0, 0, -12, 0),
                        call(0, 0, -48, 0),
                        call(0, 12, 0, 0),
                        call(0, 48, 0, 0),
                        call(1, 0, 0, 0),
                        call(0, 0, 0, 0),
                    ],
                )
                self.controller.send_key.assert_called_once_with("DPAD_LEFT")
                self.controller.send_key.reset_mock()
        self.press(keys.Key_Escape)
        self.controller.send_key.assert_called_once_with("BACK")

    def test_unbound_remote_keys_are_not_consumed(self):
        self.focus_remote()
        keys = Qt.Key
        modifiers = Qt.KeyboardModifier
        for key, modifier in (
            (keys.Key_U, modifiers.ControlModifier),
            (keys.Key_D, modifiers.ControlModifier),
            (keys.Key_H, modifiers.ControlModifier),
            (keys.Key_L, modifiers.ControlModifier),
            (keys.Key_Home, modifiers.ControlModifier),
            (keys.Key_Menu, modifiers.NoModifier),
            (keys.Key_Backspace, modifiers.ControlModifier),
            (keys.Key_PageUp, modifiers.ControlModifier),
            (keys.Key_PageDown, modifiers.ControlModifier),
            (keys.Key_Pause, modifiers.NoModifier),
            (keys.Key_MediaPlay, modifiers.NoModifier),
            (keys.Key_MediaPause, modifiers.NoModifier),
            (keys.Key_MediaTogglePlayPause, modifiers.NoModifier),
            (keys.Key_MediaPrevious, modifiers.NoModifier),
            (keys.Key_MediaNext, modifiers.NoModifier),
            (keys.Key_MediaStop, modifiers.NoModifier),
            (keys.Key_F4, modifiers.AltModifier),
        ):
            with self.subTest(key=key):
                event = QKeyEvent(QEvent.Type.KeyPress, key, modifier)
                self.assertFalse(
                    self.window.eventFilter(self.window.remote_scroll, event)
                )
        self.controller.send_key.assert_not_called()

    def test_ctrl_bracket_matches_escape_across_modes(self):
        self.focus_remote()
        self.controller.send_text = Mock()
        keys = Qt.Key
        control = Qt.KeyboardModifier.ControlModifier
        self.press(keys.Key_I)
        self.press(keys.Key_BracketLeft)
        self.controller.send_text.assert_called_once_with("[")
        self.repeat(keys.Key_BracketLeft, control)
        self.assertTrue(self.window.txt_input.hasFocus())
        self.press(keys.Key_BracketLeft, control)
        self.assertFalse(self.window.txt_input.hasFocus())
        self.repeat(keys.Key_BracketLeft, control)
        self.controller.send_text.assert_called_once_with("[")
        self.controller.send_key.assert_not_called()

        self.press(keys.Key_F2)
        self.assertTrue(self.pad.pointer_active)
        self.press(keys.Key_BracketLeft, control)
        self.assertFalse(self.pad.pointer_active)
        self.repeat(keys.Key_BracketLeft, control)
        self.controller.send_key.assert_not_called()

        self.press(keys.Key_BracketLeft, control)
        self.repeat(keys.Key_BracketLeft, control)
        self.controller.send_key.assert_called_once_with("BACK")

    def test_shortcuts_help_aliases_and_scroll(self):
        self.window.resize(self.window.minimumSize())
        self.focus_remote()
        help_body = self.window.shortcuts_body
        self.assertFalse(help_body.isVisible())
        self.press(Qt.Key.Key_F1)
        self.app.processEvents()
        self.assertTrue(help_body.isVisible())
        scroll = self.window.remote_scroll
        toggle = self.window.shortcuts_toggle
        self.assertTrue(
            scroll.viewport()
            .rect()
            .contains(toggle.mapTo(scroll.viewport(), toggle.rect().center()))
        )
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Slash,
            Qt.KeyboardModifier.ShiftModifier,
            "?",
        )
        QApplication.sendEvent(toggle, event)
        self.assertFalse(help_body.isVisible())
        self.press(Qt.Key.Key_Question)
        self.assertTrue(help_body.isVisible())
        toggle.click()
        self.assertFalse(help_body.isVisible())
        self.controller.send_key.assert_not_called()

    def test_literal_text_paste_preedit_and_tv_editing(self):
        self.focus_remote()
        self.controller.send_text = Mock()
        keys = Qt.Key
        self.press(keys.Key_I)
        editor = self.window.txt_input
        self.assertTrue(editor.hasFocus())
        self.assertEqual(self.window.input_mode.text(), "Typing mode")
        QTest.keyClicks(editor, "hello? hjkl mM!")
        self.assertEqual(editor.text(), "hello? hjkl mM!")
        self.assertEqual(
            self.controller.send_text.call_args_list,
            [call(char) for char in "hello? hjkl mM!"],
        )
        self.controller.send_text.reset_mock()
        translated = QKeyEvent(
            QEvent.Type.KeyPress,
            keys.Key_Z,
            Qt.KeyboardModifier.NoModifier,
            "y",
        )
        QApplication.sendEvent(editor, translated)
        self.controller.send_text.assert_called_once_with("y")
        self.controller.send_text.reset_mock()
        QApplication.clipboard().setText("São Paulo 東京 🐈")
        self.press(keys.Key_V, Qt.KeyboardModifier.ControlModifier)
        QApplication.sendEvent(editor, QInputMethodEvent("e", []))
        self.controller.send_text.assert_called_once_with("São Paulo 東京 🐈")
        commit = QInputMethodEvent()
        commit.setCommitString("é")
        QApplication.sendEvent(editor, commit)
        self.assertEqual(editor.text(), "hello? hjkl mM!ySão Paulo 東京 🐈é")
        self.assertEqual(
            self.controller.send_text.call_args_list,
            [call("São Paulo 東京 🐈"), call("é")],
        )
        for key in (
            keys.Key_Backspace,
            keys.Key_Delete,
            keys.Key_Left,
            keys.Key_Right,
            keys.Key_Return,
        ):
            self.press(key)
        for key in (keys.Key_H, keys.Key_J, keys.Key_K, keys.Key_M):
            self.press(key, Qt.KeyboardModifier.ControlModifier)
        self.press(keys.Key_Escape)
        self.assertFalse(editor.hasFocus())
        self.assertFalse(self.window.shortcuts_body.isVisible())
        self.assertFalse(self.pad.pointer_active)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [
                call("DEL"),
                call("FORWARD_DEL"),
                call("DPAD_LEFT"),
                call("DPAD_RIGHT"),
                call("ENTER"),
            ],
        )
        self.assertEqual(editor.text(), "")

    def test_enter_and_keypad_enter_submit_only_outside_dpad(self):
        self.focus_remote()
        keys = Qt.Key
        for mode in ("dpad", "pointer", "typing"):
            if mode == "pointer":
                self.press(keys.Key_F2)
            elif mode == "typing":
                self.press(keys.Key_I)
            self.press(keys.Key_Return)
            self.repeat(keys.Key_Return)
            self.press(keys.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
            self.assertEqual(self.window.input_session.state.mode, mode)
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [call("DPAD_CENTER")] * 2 + [call("ENTER")] * 4,
        )
        self.mouse.report.assert_not_called()

    def test_local_url_edits_and_paste_do_not_replay_the_prefix(self):
        self.focus_remote()
        self.press(Qt.Key.Key_F2)
        self.controller.send_text = Mock()
        buttons = {
            button.text(): button
            for button in self.window.keyboard_section.findChildren(QPushButton)
        }
        QApplication.clipboard().setText("https://tv.test/🐈")
        buttons["Paste"].click()
        editor = self.window.txt_input
        self.assertTrue(editor.hasFocus())
        self.assertEqual(editor.text(), "https://tv.test/🐈")
        self.controller.send_text.assert_called_once_with(editor.text())
        self.press(Qt.Key.Key_Left)
        self.press(Qt.Key.Key_Backspace)
        QApplication.clipboard().setText("?q=")
        self.press(
            Qt.Key.Key_V,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        self.assertEqual(editor.text(), "https://tv.test?q=🐈")
        self.assertEqual(
            self.controller.send_key.call_args_list,
            [call("DPAD_LEFT"), call("DEL")],
        )
        self.assertEqual(
            self.controller.send_text.call_args_list,
            [call("https://tv.test/🐈"), call("?q=")],
        )
        buttons["Enter"].click()
        self.controller.send_key.assert_called_with("ENTER")
        self.assertEqual(editor.text(), "")
        self.press(Qt.Key.Key_Escape)
        self.assertTrue(self.pad.pointer_active)

    def test_selection_and_replacement_follow_the_local_caret(self):
        self.focus_remote()
        self.press(Qt.Key.Key_I)
        editor = self.window.txt_input
        self.controller.send_text = Mock()
        QTest.keyClicks(editor, "abbbc")
        self.controller.send_text.reset_mock()
        self.controller.send_key.reset_mock()
        editor.setCursorPosition(1)
        self.assertEqual(
            self.controller.send_key.call_args_list, [call("DPAD_LEFT")] * 4
        )
        editor.setSelection(1, 2)
        QApplication.clipboard().setText("x")
        editor.paste()
        self.assertEqual(editor.text(), "axbc")
        self.controller.send_text.assert_called_once_with("x")
        self.assertEqual(
            self.controller.send_key.call_args_list[4:],
            [call("DPAD_RIGHT")] * 2 + [call("DEL")] * 2,
        )
        self.press(Qt.Key.Key_Escape)
        self.assertEqual(editor.text(), "")

    def test_click_moves_both_carets_by_visible_characters(self):
        self.focus_remote()
        self.press(Qt.Key.Key_I)
        editor = self.window.txt_input
        self.controller.send_text = Mock()
        QApplication.clipboard().setText("a👩‍💻e\u0301")
        editor.paste()
        QTest.mouseClick(
            editor,
            Qt.MouseButton.LeftButton,
            pos=QPoint(1, editor.height() // 2),
        )
        self.assertEqual(editor.cursorPosition(), 0)
        self.assertEqual(
            self.controller.send_key.call_args_list, [call("DPAD_LEFT")] * 3
        )
        QTest.keyClicks(editor, "z")
        self.assertEqual(editor.text(), "za👩‍💻e\u0301")
        self.controller.send_text.assert_called_with("z")

    def test_switching_windows_to_copy_preserves_the_local_text(self):
        self.focus_remote()
        self.press(Qt.Key.Key_I)
        self.controller.send_text = Mock()
        editor = self.window.txt_input
        QTest.keyClicks(editor, "https://")
        QApplication.sendEvent(self.window, QEvent(QEvent.Type.WindowDeactivate))
        QApplication.sendEvent(
            editor,
            QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason),
        )
        QApplication.clipboard().setText("tv.test")
        QApplication.sendEvent(
            editor,
            QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason),
        )
        self.press(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.text(), "https://tv.test")
        self.assertEqual(
            self.controller.send_text.call_args_list,
            [call(char) for char in "https://"] + [call("tv.test")],
        )
        self.window.handle_disconnected()
        self.assertEqual(editor.text(), "")

    def test_typing_restores_captured_mouse_without_another_click(self):
        if not self.pad.can_capture:
            self.skipTest("Run under X11 or Xvfb to test pointer capture")
        self.focus_remote()
        self.controller.send_text = Mock()
        keys = Qt.Key
        for _ in range(2):
            QTest.mouseClick(
                self.pad,
                Qt.MouseButton.LeftButton,
                pos=self.pad.rect().center(),
            )
        self.assertIs(self.pad.mouseGrabber(), self.pad)
        self.press(keys.Key_Return)
        self.controller.send_key.assert_called_once_with("ENTER")
        self.controller.send_key.reset_mock()
        self.press(keys.Key_I)
        self.assertTrue(self.window.txt_input.hasFocus())
        self.assertFalse(self.pad.pointer_active)
        self.assertIsNone(self.pad.mouseGrabber())
        QTest.keyClicks(self.window.txt_input, "tv.test")
        self.press(keys.Key_Escape)
        self.repeat(keys.Key_Escape)
        self.assertEqual(self.window.input_mode.text(), "Pointer mode")
        self.assertIs(self.pad.mouseGrabber(), self.pad)
        self.move(self.pad.mapFromGlobal(self.pad.last_pos) + QPoint(5, -3))
        self.assertEqual(
            self.mouse.report.call_args_list,
            [call(1, 0, 0, 0), call(0, 0, 0, 0), call(0, 5, -3, 0)],
        )
        self.assertEqual(
            self.controller.send_text.call_args_list,
            [call(char) for char in "tv.test"],
        )
        self.controller.send_key.assert_not_called()

    def test_typing_restores_keyboard_pointer_without_grabbing_mouse(self):
        self.focus_remote()
        keys = Qt.Key
        self.press(keys.Key_F2)
        self.press(keys.Key_I)
        self.press(keys.Key_BracketLeft, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.window.input_mode.text(), "Pointer mode")
        self.assertIsNone(self.pad.mouseGrabber())
        self.press(keys.Key_H)
        self.mouse.report.assert_called_once_with(0, -12, 0, 0)
        self.press(keys.Key_Escape)
        self.assertEqual(self.window.input_mode.text(), "D-pad mode")
        self.controller.send_key.assert_not_called()

    def test_interrupted_typing_does_not_restore_pointer(self):
        self.focus_remote()
        keys = Qt.Key
        for interruption in ("focus change", "trackpad reconnect"):
            with self.subTest(interruption=interruption):
                self.press(keys.Key_F2)
                self.press(keys.Key_I)
                if interruption == "focus change":
                    self.window.remote_scroll.setFocus()
                    self.window.txt_input.setFocus()
                else:
                    self.mouse.failed.emit("Disconnected")
                    self.mouse.ready.emit()
                self.press(keys.Key_Escape)
                self.assertEqual(self.window.input_mode.text(), "D-pad mode")
                self.controller.send_key.assert_not_called()

    def test_window_deactivation_releases_capture_and_held_button(self):
        if not self.pad.can_capture:
            self.skipTest("Run under X11 or Xvfb to test pointer capture")
        self.focus_remote()
        origin = self.pad.rect().center()
        QTest.mouseClick(self.pad, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mousePress(self.pad, Qt.MouseButton.LeftButton, pos=origin)
        QApplication.sendEvent(self.window, QEvent(QEvent.Type.WindowDeactivate))
        QTest.mouseRelease(self.pad, Qt.MouseButton.LeftButton, pos=origin)
        self.assertIsNone(self.pad.mouseGrabber())
        self.assertEqual(self.window.input_mode.text(), "D-pad mode")
        self.assertEqual(
            self.mouse.report.call_args_list,
            [call(1, 0, 0, 0), call(0, 0, 0, 0)],
        )
        self.controller.send_key.assert_not_called()

    def test_leaving_remote_tab_during_typing_discards_pointer_return(self):
        self.focus_remote()
        self.press(Qt.Key.Key_F2)
        self.press(Qt.Key.Key_I)
        self.window.tabs.setCurrentWidget(self.window.settings_tab)
        self.assertEqual(self.window.input_mode.text(), "D-pad mode")
        self.window.tabs.setCurrentWidget(self.window.remote_scroll)
        self.window.txt_input.setFocus()
        self.press(Qt.Key.Key_Escape)
        self.assertEqual(self.window.input_mode.text(), "D-pad mode")
        self.controller.send_key.assert_not_called()

    def test_shortcuts_are_scoped_to_remote_and_not_pairing(self):
        self.focus_remote()
        keys = Qt.Key
        self.press(keys.Key_F2)
        self.window.tabs.setCurrentWidget(self.window.settings_tab)
        self.assertFalse(self.pad.pointer_active)
        for tab in (self.window.settings_tab, self.window.devices_tab):
            self.window.tabs.setCurrentWidget(tab)
            self.window.tabs.tabBar().setFocus()
            self.press(keys.Key_H)
            self.press(keys.Key_F1)
        self.window.tabs.setCurrentWidget(self.window.remote_scroll)
        self.mouse.pinRequested.emit()
        self.assertFalse(self.window.keyboard_section.isEnabled())
        QTest.keyClicks(self.window.trackpad_pin, "hjkM?")
        self.press(keys.Key_F2)
        self.assertEqual(self.window.trackpad_pin.text(), "hjkM?")
        self.window.handle_disconnected()
        self.focus_remote()
        self.press(keys.Key_F2)
        self.press(keys.Key_J, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(self.pad.pointer_active)
        self.assertFalse(self.window.shortcuts_body.isVisible())
        self.controller.send_key.assert_not_called()
        self.mouse.report.assert_not_called()

    def test_pointer_failure_returns_keys_to_dpad(self):
        self.focus_remote()
        self.press(Qt.Key.Key_F2)
        self.mouse.failed.emit("Disconnected")
        self.press(Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(self.pad.pointer_active)
        self.assertEqual(self.window.input_mode.text(), "D-pad mode")
        self.press(Qt.Key.Key_H)
        self.controller.send_key.assert_called_once_with("DPAD_LEFT")
        self.mouse.report.assert_not_called()

    def test_capture_motion_click_scroll_and_escape(self):
        if not self.pad.can_capture:
            self.skipTest("Run under X11 or Xvfb to test pointer capture")
        origin = self.pad.rect().center()
        target = origin + QPoint(16, -9)
        QTest.mouseClick(self.pad, Qt.MouseButton.LeftButton, pos=origin)
        self.assertTrue(self.pad.captured)
        self.mouse.report.assert_not_called()
        self.move(target)
        QTest.mouseClick(self.pad, Qt.MouseButton.LeftButton, pos=target)
        wheel = QWheelEvent(
            QPointF(target),
            QPointF(self.pad.mapToGlobal(target)),
            QPoint(),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(self.pad, wheel)
        QTest.keyClick(self.pad, Qt.Key.Key_Escape)
        self.assertFalse(self.pad.captured)
        self.assertEqual(
            self.mouse.report.call_args_list,
            [
                call(0, 16, -9, 0),
                call(1, 0, 0, 0),
                call(0, 0, 0, 0),
                call(0, 0, 0, 1),
            ],
        )
        self.controller.send_key.assert_not_called()

    def test_drag_and_tap_without_capture(self):
        self.pad.can_capture = False
        origin = self.pad.rect().center()
        target = origin + QPoint(24, 12)
        QTest.mousePress(self.pad, Qt.MouseButton.LeftButton, pos=origin)
        self.move(target, Qt.MouseButton.LeftButton)
        QTest.mouseRelease(self.pad, Qt.MouseButton.LeftButton, pos=target)
        QTest.mouseClick(self.pad, Qt.MouseButton.LeftButton, pos=origin)
        self.assertEqual(
            self.mouse.report.call_args_list,
            [call(0, 24, 12, 0), call(1, 0, 0, 0), call(0, 0, 0, 0)],
        )
        self.controller.send_key.assert_not_called()

    def test_click_buttons_and_dpad(self):
        buttons = {
            button.text(): button for button in self.window.findChildren(QPushButton)
        }
        buttons["Left click"].click()
        buttons["Right click"].click()
        self.assertEqual(
            self.mouse.report.call_args_list,
            [
                call(1, 0, 0, 0),
                call(0, 0, 0, 0),
                call(2, 0, 0, 0),
                call(0, 0, 0, 0),
            ],
        )
        self.controller.send_key.assert_not_called()
        buttons["▲"].click()
        self.controller.send_key.assert_called_once_with("DPAD_UP")


class TestRemoteLayout(RemoteUiCase):
    def test_window_exposes_desktop_icon_at_panel_and_launcher_sizes(self):
        self.assertEqual(self.app.desktopFileName(), "android-tv-remote")
        for size in (16, 32, 128):
            with self.subTest(size=size):
                pixmap = self.window.windowIcon().pixmap(size)
                self.assertEqual((pixmap.width(), pixmap.height()), (size, size))

    def test_installed_solarized_stylesheet_drives_custom_surfaces(self):
        with (
            TemporaryDirectory() as directory,
            patch.dict(os.environ, QT_SOLARIZED_DIR=directory),
        ):
            stylesheet = (
                "QLineEdit { background-color: #142536; alternate-background-color: #253647;"
                " color: #eeccaa; selection-background-color: #008877; }"
            )
            Path(directory, "solarized-dark.qss").write_text(
                stylesheet, encoding="utf-8"
            )
            base = solarized_stylesheet("dark")
        self.assertEqual(base, stylesheet)
        palette = surface_palette(base, "dark")
        for role, expected in (
            (QPalette.ColorRole.Window, "#142536"),
            (QPalette.ColorRole.Button, "#253647"),
            (QPalette.ColorRole.WindowText, "#eeccaa"),
            (QPalette.ColorRole.Highlight, "#008877"),
        ):
            self.assertEqual(palette.color(role).name(), expected)

    def test_bundled_solarized_without_the_arch_package(self):
        with (
            TemporaryDirectory() as directory,
            patch.dict(os.environ, QT_SOLARIZED_DIR=directory),
        ):
            for variant, card, section in (
                ("dark", "#002b36", "#073642"),
                ("light", "#fdf6e3", "#eee8d5"),
            ):
                with self.subTest(variant=variant):
                    palette = surface_palette(solarized_stylesheet(variant), variant)
                    self.assertEqual(
                        palette.color(QPalette.ColorRole.Window).name(), card
                    )
                    self.assertEqual(
                        palette.color(QPalette.ColorRole.Button).name(), section
                    )

    def test_solarized_variant_respects_launcher_and_environment(self):
        app = Mock()
        apply_variant = Mock()
        with patch.dict(os.environ, QT_SOLARIZED_THEME="light"):
            app.styleSheet.return_value = ""
            follow_solarized_variant(app, apply_variant)
            app.styleSheet.return_value = (
                "file:///usr/share/qt-solarized/solarized-dark.qss"
            )
            follow_solarized_variant(app, apply_variant)
        self.assertEqual(apply_variant.call_args_list, [call("light"), call("dark")])
        app.styleHints.assert_not_called()

    def test_initial_variant_uses_palette_only_for_unknown_scheme(self):
        app = Mock()
        app.styleSheet.return_value = ""
        with patch.dict(os.environ, QT_SOLARIZED_THEME="auto"):
            for scheme, lightness, expected in (
                (Qt.ColorScheme.Dark, 255, "dark"),
                (Qt.ColorScheme.Light, 0, "light"),
                (Qt.ColorScheme.Unknown, 0, "dark"),
                (Qt.ColorScheme.Unknown, 255, "light"),
            ):
                with self.subTest(scheme=scheme, lightness=lightness):
                    app.styleHints().colorScheme.return_value = scheme
                    app.palette().color().lightness.return_value = lightness
                    apply_variant = Mock()
                    follow_solarized_variant(app, apply_variant)
                    apply_variant.assert_called_once_with(expected)

    def test_open_remote_follows_qt_color_scheme(self):
        def change_scheme(scheme):
            self.app.styleHints().colorSchemeChanged.emit(scheme)
            self.app.processEvents()

        roles = QPalette.ColorRole
        dark, light = Qt.ColorScheme.Dark, Qt.ColorScheme.Light
        original = self.app.palette().color(roles.Window)
        self.addCleanup(change_scheme, dark if original.lightness() < 128 else light)
        danger = self.window.findChild(QPushButton, "btn_danger")
        for scheme, variant, accent in (
            (dark, "dark", "#ef897a"),
            (light, "light", "#a22c24"),
            (Qt.ColorScheme.Unknown, "light", "#a22c24"),
            (dark, "dark", "#ef897a"),
        ):
            with self.subTest(scheme=scheme):
                change_scheme(scheme)
                expected = surface_palette(solarized_stylesheet(variant), variant)
                self.assertEqual(self.app.palette().window(), expected.window())
                self.assertEqual(self.pad.palette().button(), expected.button())
                self.assertEqual(danger.palette().buttonText().color().name(), accent)
                icon = self.window.windowIcon().pixmap(64).toImage()
                self.assertFalse(icon.isNull())
                screen_color = "#073642" if variant == "dark" else "#eee8d5"
                self.assertEqual(icon.pixelColor(28, 22).name(), screen_color)

    def test_selected_tab_renders_high_contrast_bold_text(self):
        bar = self.window.tabs.tabBar()
        hints = self.app.styleHints()
        dark, light = Qt.ColorScheme.Dark, Qt.ColorScheme.Light
        original = self.app.palette().window().color()
        self.addCleanup(self.app.processEvents)
        self.addCleanup(
            hints.colorSchemeChanged.emit,
            dark if original.lightness() < 128 else light,
        )

        def ink_pixels(index, scheme):
            image = bar.grab(bar.tabRect(index).adjusted(8, 5, -8, -5)).toImage()
            levels = (
                image.pixelColor(column, row).lightness()
                for row in range(image.height())
                for column in range(image.width())
            )
            return sum(
                level > 175 if scheme == dark else level < 90 for level in levels
            )

        for scheme in (dark, light):
            hints.colorSchemeChanged.emit(scheme)
            self.app.processEvents()
            for index in range(bar.count()):
                with self.subTest(scheme=scheme, tab=bar.tabText(index)):
                    bar.setCurrentIndex(index)
                    self.app.processEvents()
                    bold = ink_pixels(index, scheme)
                    bar.setStyleSheet("QTabBar::tab:selected { font-weight: normal; }")
                    self.app.processEvents()
                    normal = ink_pixels(index, scheme)
                    bar.setStyleSheet("")
                    self.assertGreater(normal, 0)
                    self.assertGreater(bold, normal)

    def test_navigation_columns_scroll_together(self):
        self.window.resize(self.window.minimumSize())
        self.app.processEvents()
        scroll = self.window.remote_scroll
        navigation = scroll.widget().layout().itemAt(0).widget()
        self.assertIsInstance(navigation, Surface)
        self.assertEqual(navigation.accessibleName(), "Navigation")
        self.assertTrue(navigation.isAncestorOf(self.pad))
        buttons = {
            button.text(): button for button in navigation.findChildren(QPushButton)
        }
        pad_left = self.pad.mapTo(navigation, QPoint()).x()
        for label in ("▲", "▼", "◀", "▶", "OK", "Back", "Home", "Menu"):
            button = buttons[label]
            self.assertLess(
                button.mapTo(navigation, button.rect().topRight()).x(), pad_left
            )
        for label in ("Left click", "Right click"):
            self.assertGreater(
                buttons[label].mapTo(navigation, QPoint()).y(),
                self.pad.mapTo(navigation, self.pad.rect().bottomLeft()).y(),
            )
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        scrollbar = scroll.verticalScrollBar()
        self.assertGreater(scrollbar.maximum(), 0)
        viewport = scroll.viewport()
        original_top = self.pad.mapTo(viewport, QPoint()).y()
        scrollbar.setValue(scrollbar.maximum())
        self.assertEqual(
            self.pad.mapTo(viewport, QPoint()).y(),
            original_top - scrollbar.value(),
        )

    def test_navigation_resizes_proportionally(self):
        navigation = self.window.remote_tab.layout().itemAt(0).widget()
        center = navigation.findChild(QPushButton, "btn_center")
        sizes = []
        for width in (640, 960):
            self.window.resize(width, 800)
            self.app.processEvents()
            dpad_width = self.window.dpad_card.width()
            self.assertAlmostEqual(
                dpad_width / (dpad_width + self.window.trackpad_card.width()),
                5 / 11,
                delta=0.01,
            )
            self.assertEqual(
                self.window.remote_scroll.horizontalScrollBar().maximum(), 0
            )
            sizes.append((center.width(), self.pad.width()))
        for narrow, wide in zip(*sizes):
            self.assertGreater(wide, narrow)

    def test_navigation_card_uses_one_third_of_large_viewport(self):
        scroll = self.window.remote_scroll
        navigation = scroll.widget().layout().itemAt(0).widget()
        heights = []
        for width, height in ((1920, 1080), (2560, 1080), (2560, 1440)):
            with self.subTest(width=width, height=height):
                self.window.resize(width, height)
                self.app.processEvents()
                self.assertAlmostEqual(
                    navigation.height() / scroll.viewport().height(),
                    1 / 3,
                    delta=0.04,
                )
                self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
                heights.append(navigation.height())
        self.assertEqual(heights[0], heights[1])
        self.assertGreater(heights[2], heights[1])

    def test_columns_reflow_without_reordering_buttons(self):
        power, volume = self.window.power_section, self.window.volume_section
        for width in (540, 960, 540):
            self.window.resize(width, 800)
            self.app.processEvents()
            self.assertEqual(power.y() == volume.y(), width == 960)
            buttons = volume.findChildren(QPushButton)
            self.assertEqual(
                [button.text() for button in buttons],
                ["Vol −", "Mute", "Vol +"],
            )
            self.assertEqual(len({button.y() for button in buttons}), 1)
            self.assertEqual(
                self.window.remote_scroll.horizontalScrollBar().maximum(), 0
            )
        volume.findChildren(QPushButton)[1].click()
        self.controller.send_key.assert_called_once_with("VOLUME_MUTE")

    def test_sections_and_cards_are_opaque_but_gutters_are_clear(self):
        self.window.resize(960, 800)
        self.app.processEvents()
        card = self.window.dpad_card
        navigation = self.window.remote_scroll.body.itemAt(0).widget()
        image = self.window.grab().toImage()

        def surface_color(widget):
            return image.pixelColor(
                widget.mapTo(self.window, QPoint(widget.width() // 2, 4))
            )

        section_color, card_color = surface_color(navigation), surface_color(card)
        self.assertEqual((section_color.alpha(), card_color.alpha()), (255, 255))
        self.assertNotEqual(section_color, card_color)
        if sys.platform.startswith("linux"):
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            gap = navigation.mapTo(
                self.window, navigation.rect().bottomLeft() + QPoint(24, 4)
            )
            self.assertEqual(image.pixelColor(gap).alpha(), 0)


class TestDevicesAndPairing(RemoteUiCase):
    def test_retry_and_reconnect(self):
        self.window.handle_connected()
        self.assertIs(self.window.pointer_client, self.mouse)
        self.mouse.start.assert_called_once_with("192.0.2.1", 8987)
        self.mouse.failed.emit("Approve the connection on the TV.")
        self.assertEqual(
            self.window.connection_state.text(),
            "Remote connected · Trackpad unavailable",
        )
        self.assertFalse(self.pad.isEnabled())
        self.assertFalse(self.window.trackpad_buttons.isEnabled())
        self.assertTrue(self.window.trackpad_retry.isVisible())
        self.window.findChild(QPushButton, "btn_center").click()
        self.controller.send_key.assert_called_once_with("DPAD_CENTER")
        self.window.trackpad_retry.click()
        replacement = self.window.pointer_client
        self.assertIsNot(replacement, self.mouse)
        self.mouse.close.assert_called_once_with()
        self.assertFalse(self.window.trackpad_retry.isVisible())
        replacement.ready.emit()
        self.assertEqual(
            self.window.connection_state.text(),
            "Remote connected · Trackpad ready",
        )
        self.assertTrue(self.window.trackpad_buttons.isEnabled())
        self.window.handle_disconnected()
        self.assertFalse(self.window.dpad_card.isEnabled())
        self.assertTrue(self.window.connection_state.isHidden())
        self.assertFalse(self.pad.isEnabled())
        replacement.close.assert_called_once_with()
        self.controller.ip_address = "192.0.2.2"
        self.window.handle_connected()
        self.window.pointer_client.start.assert_called_once_with("192.0.2.2", 8987)

    def test_native_pairing_ui(self):
        self.window.resize(self.window.minimumSize())
        self.mouse.pairingNeeded.emit()
        self.assertEqual(self.window.trackpad_retry.text(), "Pair trackpad")
        self.window.trackpad_retry.click()
        self.mouse.request_pairing.assert_called_once_with()
        self.mouse.pinRequested.emit()
        self.assertEqual(
            self.window.connection_state.text(),
            "Remote connected · Trackpad needs PIN",
        )
        self.app.processEvents()
        pin_row = self.window.trackpad_pin_row
        navigation = self.window.remote_tab.layout().itemAt(0).widget()
        self.assertTrue(pin_row.isVisible())
        self.assertTrue(
            navigation.contentsRect().contains(
                pin_row.mapTo(navigation, pin_row.rect().bottomRight())
            )
        )
        self.assertGreaterEqual(self.pad.height(), self.pad.minimumHeight())
        QTest.keyClicks(self.window.trackpad_pin, "047082")
        QTest.keyClick(self.window.trackpad_pin, Qt.Key.Key_Return)
        self.mouse.submit_pin.assert_called_once_with("047082")
        self.assertEqual(self.window.trackpad_pin.text(), "")
        self.controller.send_key.assert_not_called()

    def test_device_cards_follow_discovery_selection_and_connection(self):
        self.window.tabs.setCurrentWidget(self.window.devices_tab)
        self.assertTrue(self.window.empty_devices.isVisible())
        self.assertFalse(self.window.repair_button.isEnabled())
        info = {
            "name": "Shield (living room)",
            "ip": self.controller.ip_address,
            "port": 6466,
        }
        self.window.device_found_sig.emit(info)
        self.window.device_found_sig.emit(info)
        listing = self.window.device_list_widget
        self.assertEqual(listing.count(), 1)
        self.assertFalse(self.window.empty_devices.isVisible())
        self.app.processEvents()
        viewport = listing.viewport()
        row = listing.visualItemRect(listing.item(0))
        self.assertEqual(
            viewport.grab().toImage().pixelColor(row.center()),
            self.app.palette().color(QPalette.ColorRole.Window),
        )
        listing.setCurrentRow(0)
        self.assertTrue(self.window.repair_button.isEnabled())
        self.assertEqual(listing.item(0).data(DeviceDelegate.status_role), "Connected")
        self.assertEqual(self.window.connection_title.text(), info["name"])
        self.controller.is_connected = False
        self.controller.is_paired = Mock(return_value=True)
        self.window.handle_disconnected()
        self.assertEqual(listing.item(0).text(), info["name"])
        self.assertEqual(listing.item(0).data(DeviceDelegate.status_role), "Paired")
        self.window.device_lost_sig.emit(info)
        self.assertTrue(self.window.empty_devices.isVisible())
        self.assertFalse(self.window.repair_button.isEnabled())

    def test_recovery_requires_explicit_confirmation(self):
        self.controller.reset_keys = AsyncMock(return_value=True)

        async def clear(answer):
            with patch.object(QMessageBox, "question", return_value=answer):
                await self.window.reset_pairing_keys()

        asyncio.run(clear(QMessageBox.StandardButton.No))
        self.controller.reset_keys.assert_not_awaited()
        asyncio.run(clear(QMessageBox.StandardButton.Yes))
        self.controller.reset_keys.assert_awaited_once()
        self.mouse.record.unlink.assert_not_called()
