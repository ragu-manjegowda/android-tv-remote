# Copyright (c) 2025 Rex Ackermann. All rights reserved.
# Modified by Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from android_tv_remote.core.config import Config
from android_tv_remote.core.controller import AndroidTVController
from androidtvremote2 import AndroidTVRemote
from androidtvremote2.remotemessage_pb2 import RemoteDirection, RemoteMessage
from google.protobuf.internal.decoder import _DecodeVarint


class TestTVRemote(unittest.IsolatedAsyncioTestCase):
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

    def test_config_defaults(self):
        self.assertEqual(self.config.APP_NAME, "Android TV Remote")
        self.assertEqual(
            json.loads(Config.CONFIG_FILE.read_text()),
            {
                "last_connected_device_ip": None,
                "paired_devices": [],
                "trackpad_backend": "shield",
                "adb_path": "adb",
                "keymaps": Config.DEFAULT_CONFIG["keymaps"],
            },
        )

    def test_config_persistence(self):
        self.config.set("trackpad_backend", "adb")
        self.assertEqual(Config().get("trackpad_backend"), "adb")

    def test_migration_preserves_active_settings_and_pairing_keys(self):
        active = {
            "paired_devices": ["192.0.2.1"],
            "last_connected_device_ip": "192.0.2.1",
            "trackpad_backend": "adb",
            "adb_path": "/opt/platform-tools/adb",
        }
        old = dict(
            active,
            theme="dark",
            screen_mirroring={},
            input={},
            audio_forwarding=True,
            scrcpy_path="scrcpy",
        )
        Config.CONFIG_FILE.write_text(json.dumps(old))
        cert = Config.KEYS_DIR / "cert.pem"
        cert.write_bytes(b"existing certificate")
        expected = dict(active, keymaps=Config.DEFAULT_CONFIG["keymaps"])
        self.assertEqual(Config().settings, expected)
        self.assertEqual(json.loads(Config.CONFIG_FILE.read_text()), expected)
        self.assertEqual(cert.read_bytes(), b"existing certificate")
        with patch.object(Config, "save_config") as save:
            Config()
            save.assert_not_called()

    def test_partial_keymaps_keep_overrides_and_gain_missing_defaults(self):
        overrides = {"left": ["A"], "volume_mute": []}
        saved = {
            "keymaps": overrides,
            "paired_devices": ["192.0.2.1"],
            "trackpad_backend": "adb",
            "extra_setting": {"user_option": False},
        }
        Config.CONFIG_FILE.write_text(json.dumps(saved))
        updated = Config()
        expected = Config.DEFAULT_CONFIG["keymaps"] | overrides
        self.assertEqual(updated.get("keymaps"), expected)
        self.assertEqual(
            json.loads(Config.CONFIG_FILE.read_text())["keymaps"], expected
        )
        self.assertEqual(expected["media_play_pause"], ["Space"])
        self.assertEqual(expected["click"], ["Space"])
        self.assertEqual(Config.DEFAULT_CONFIG["keymaps"]["left"], ["H"])
        self.assertEqual(
            updated.settings,
            Config.DEFAULT_CONFIG | saved | {"keymaps": expected},
        )
        with patch.object(Config, "save_config") as save:
            Config()
            save.assert_not_called()

    def test_missing_settings_are_filled_without_sharing_defaults(self):
        Config.CONFIG_FILE.write_text('{"paired_devices": []}')
        migrated = Config()
        self.assertEqual(
            json.loads(Config.CONFIG_FILE.read_text()), Config.DEFAULT_CONFIG
        )
        migrated.get("paired_devices").append("192.0.2.2")
        self.assertEqual(Config.DEFAULT_CONFIG["paired_devices"], [])
        with self.assertRaises(KeyError):
            migrated.set("theme", "light")

    async def test_controller_initialization(self):
        with patch("android_tv_remote.core.controller.cfg", self.config):
            controller = AndroidTVController()
        self.assertFalse(controller.is_connected)
        self.assertIsNone(controller.ip_address)
        cert = self.config.KEYS_DIR / "cert.pem"
        key = self.config.KEYS_DIR / "key.pem"
        self.assertEqual(Path(controller.cert_path), cert)
        self.assertEqual(Path(controller.key_path), key)
        self.assertFalse(cert.exists())
        self.assertFalse(key.exists())
        with patch.object(controller, "_check_port", new=AsyncMock(return_value=False)):
            self.assertTrue(await controller.connect("192.0.2.1", wait_for_ready=False))
        self.assertTrue(cert.is_file())
        self.assertTrue(key.is_file())

    async def connect_mock_tv(self):
        loop = asyncio.get_running_loop()
        controller = AndroidTVController()
        client = AndroidTVRemote("test", "", "", "192.0.2.1")
        self.addCleanup(client.disconnect)
        transport = Mock(spec=asyncio.Transport)
        transport.is_closing.return_value = False

        def receive(message):
            payload = message.SerializeToString()
            self.assertLess(len(payload), 128)
            protocol.data_received(bytes([len(payload)]) + payload)

        async def connect(factory, *args, **kwargs):
            nonlocal protocol
            protocol = factory()
            protocol.connection_made(transport)
            message = RemoteMessage()
            message.remote_start.started = True
            receive(message)
            return transport, protocol

        protocol = None
        with (
            patch.object(client, "_create_ssl_context", new=AsyncMock()),
            patch.object(loop, "create_connection", connect),
        ):
            await client.async_connect()
        controller.client = client
        controller.is_connected = True
        return controller, receive, transport

    async def test_port_probe_closes_its_writer(self):
        writer = Mock(spec=asyncio.StreamWriter)
        with patch("asyncio.open_connection", return_value=(None, writer)):
            self.assertTrue(await AndroidTVController()._check_port("127.0.0.1", 6466))
        writer.close.assert_called_once_with()
        writer.wait_closed.assert_awaited_once_with()

    async def test_port_probe_propagates_shutdown_cancellation(self):
        with patch("asyncio.open_connection", side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError):
                await AndroidTVController()._check_port("127.0.0.1", 6466)

    def sent_message(self, transport):
        frame = b"".join(args[0] for args, kwargs in transport.write.call_args_list)
        self.assertTrue(frame)
        size, offset = _DecodeVarint(frame, 0)
        self.assertEqual(size, len(frame) - offset)
        return RemoteMessage.FromString(frame[offset:])

    async def test_remote_actions_send_distinct_android_key_codes(self):
        controller, _, transport = await self.connect_mock_tv()
        for key, code in (
            ("DPAD_CENTER", 23),
            ("ENTER", 66),
            ("BOOKMARK", 174),
            ("FULLSCREEN", 325),
        ):
            with self.subTest(key=key):
                transport.write.reset_mock()
                controller.send_key(key)
                event = self.sent_message(transport).remote_key_inject
                self.assertEqual(event.key_code, code)
                self.assertEqual(event.direction, RemoteDirection.SHORT)

    async def test_text_is_inserted_once_into_current_tv_field(self):
        controller, receive, transport = await self.connect_mock_tv()
        url = "https://example.test/?" + "q=São東京&" * 30
        for field, text in ((21, "h"), (21, "i"), (22, url)):
            message = RemoteMessage()
            message.remote_ime_key_inject.app_info.counter = 7
            message.remote_ime_key_inject.text_field_status.counter_field = field
            receive(message)
            transport.write.reset_mock()
            controller.send_text(text)
            batch = self.sent_message(transport).remote_ime_batch_edit
            self.assertEqual((batch.ime_counter, batch.field_counter), (7, field))
            self.assertEqual(len(batch.edit_info), 1)
            edit = batch.edit_info[0]
            self.assertTrue(edit.insert)
            self.assertEqual(edit.text_field_status.value, text)
            self.assertEqual(edit.text_field_status.start, edit.text_field_status.end)

    def test_empty_and_disconnected_input_does_not_send(self):
        controller = AndroidTVController()
        controller.client = Mock(spec=AndroidTVRemote)
        controller.send_text("do not send")
        controller.is_connected = True
        controller.send_text("")
        controller.client.send_text.assert_not_called()

    def test_text_send_errors_do_not_log_typed_content(self):
        controller = AndroidTVController()
        controller.is_connected = True
        controller.client = Mock(spec=AndroidTVRemote)
        controller.client.send_text.side_effect = ValueError("private text")
        with self.assertLogs("android_tv_remote.core.controller", "ERROR") as logs:
            controller.send_text("private text")
        self.assertIn("ValueError", logs.output[0])
        self.assertNotIn("private text", logs.output[0])


if __name__ == "__main__":
    unittest.main()
