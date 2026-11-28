# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PyQt6.QtCore import QCoreApplication, QEvent, QTimer
from PyQt6.QtWidgets import QApplication

from android_tv_remote.ui import app as ui


class TestShutdown(unittest.TestCase):
    def run_session(self, *, retire_mouse=False, quit_directly=False):
        app = QApplication.instance() or ui.create_application()
        directory = Path(self.enterContext(TemporaryDirectory()))
        record = directory / "shield-trackpad" / "127.0.0.1.pem"
        record.parent.mkdir()
        record.write_bytes(b"# " + b"0" * 64 + b"\ntest")
        writer = Mock(spec=asyncio.StreamWriter)
        controller_client = Mock()
        sessions = []

        async def login(mouse, identity, fingerprint):
            mouse.writer = writer
            return asyncio.StreamReader(), fingerprint, 1000

        def start(window):
            window.tv_controller.ip_address = "127.0.0.1"
            window.tv_controller.client = controller_client
            window.tv_controller.is_connected = True
            window._connect_trackpad()
            mouse = window.pointer_client
            sessions.append(mouse.task)

            def finish():
                mouse.report(0, 1, 1)
                if retire_mouse:
                    window._disconnect_trackpad()
                    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                if quit_directly:
                    app.quit()
                else:
                    window.close()

            mouse.ready.connect(lambda: QTimer.singleShot(0, finish))

        watchdog = QTimer()
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(app.quit)
        watchdog.start(5000)
        with (
            patch.object(ui, "create_application", return_value=app),
            patch.object(ui, "DeviceDiscovery") as discovery,
            patch.object(ui.cfg, "KEYS_DIR", directory),
            patch.object(ui.cfg, "settings", ui.cfg.DEFAULT_CONFIG),
            patch.object(ui.ShieldMouse, "_login", login),
            patch.object(ui.AndroidTVRemoteApp, "auto_connect_startup", start),
        ):
            ui.main()
        self.assertTrue(watchdog.isActive(), "application did not shut down on request")
        watchdog.stop()
        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0].cancelled(), "Shield reader failed during cleanup")
        self.assertFalse(asyncio.all_tasks(sessions[0].get_loop()))
        writer.close.assert_called_once_with()
        controller_client.disconnect.assert_called_once_with()
        discovery.return_value.stop_discovery.assert_called_once_with()

    def test_close_window_with_active_shield_reader(self):
        self.run_session()

    def test_application_quit_with_active_shield_reader(self):
        self.run_session(quit_directly=True)

    def test_retiring_mouse_keeps_timer_alive_until_reader_finishes(self):
        self.run_session(retire_mouse=True)
