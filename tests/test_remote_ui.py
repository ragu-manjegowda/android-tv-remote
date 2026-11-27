import asyncio
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, call, patch

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent, QPalette, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from android_tv_remote.ui.app import AndroidTVRemoteApp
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
        self.close = Mock()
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
    def test_installed_solarized_stylesheet_drives_custom_surfaces(self):
        with TemporaryDirectory() as directory, patch.dict(
            os.environ, QT_SOLARIZED_DIR=directory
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
        with TemporaryDirectory() as directory, patch.dict(
            os.environ, QT_SOLARIZED_DIR=directory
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
