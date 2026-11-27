import os
import sys
import unittest
from unittest.mock import Mock, call, patch

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QGroupBox, QPushButton

from tv_remote_app import AndroidTVRemoteApp, create_application


class FakeMouse(QObject):
    ready = pyqtSignal()
    failed = pyqtSignal(str)
    pairingNeeded = pyqtSignal()
    pinRequested = pyqtSignal()

    def __init__(self, keys_dir, parent):
        super().__init__(parent)
        self.host = "192.0.2.1"
        self.start = Mock()
        self.close = Mock()
        self.report = Mock()
        self.request_pairing = Mock()
        self.submit_pin = Mock()


class TestTrackpad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sys.platform.startswith("linux") and not (
            os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
        ):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        if os.getenv("QT_QPA_PLATFORM") == "offscreen":
            os.environ.setdefault("QT_QPA_PLATFORMTHEME", "generic")
        cls.app = QApplication.instance() or create_application()

    def setUp(self):
        for target in (
            "tv_remote_app.DeviceDiscovery",
            "tv_remote_app.AndroidTVRemoteApp.auto_connect_startup",
        ):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        mouse_patch = patch("tv_remote_app.ShieldMouse", FakeMouse)
        mouse_patch.start()
        self.addCleanup(mouse_patch.stop)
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

    def test_navigation_columns_scroll_together(self):
        self.window.resize(self.window.minimumSize())
        self.app.processEvents()
        scroll = self.window.remote_scroll
        navigation = scroll.widget().layout().itemAt(0).widget()
        self.assertIsInstance(navigation, QGroupBox)
        self.assertEqual(navigation.title(), "Navigation")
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
            dpad_width = navigation.layout().itemAt(0).geometry().width()
            self.assertAlmostEqual(
                dpad_width / (dpad_width + self.pad.width()),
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

    def test_retry_and_reconnect(self):
        self.window.handle_connected()
        self.assertIs(self.window.pointer_client, self.mouse)
        self.mouse.start.assert_called_once_with("192.0.2.1", 8987)
        self.mouse.failed.emit("Approve the connection on the TV.")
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
        self.assertTrue(self.window.trackpad_buttons.isEnabled())
        self.window.handle_disconnected()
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
        self.app.processEvents()
        pin_row = self.window.trackpad_pin_row
        navigation = self.window.remote_tab.layout().itemAt(0).widget()
        self.assertTrue(pin_row.isVisible())
        self.assertTrue(navigation.contentsRect().contains(pin_row.geometry()))
        self.assertGreaterEqual(self.pad.height(), self.pad.minimumHeight())
        QTest.keyClicks(self.window.trackpad_pin, "047082")
        QTest.keyClick(self.window.trackpad_pin, Qt.Key.Key_Return)
        self.mouse.submit_pin.assert_called_once_with("047082")
        self.assertEqual(self.window.trackpad_pin.text(), "")
        self.controller.send_key.assert_not_called()
