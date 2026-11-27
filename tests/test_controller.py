import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from android_tv_remote.core.config import Config
from android_tv_remote.core.controller import AndroidTVController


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
        self.assertEqual(Config().settings, active)
        self.assertEqual(json.loads(Config.CONFIG_FILE.read_text()), active)
        self.assertEqual(cert.read_bytes(), b"existing certificate")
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


if __name__ == "__main__":
    unittest.main()
