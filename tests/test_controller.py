import unittest
from copy import deepcopy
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
                DEFAULT_CONFIG=deepcopy(Config.DEFAULT_CONFIG),
            )
        )
        self.config = Config()

    def test_config_defaults(self):
        self.assertEqual(self.config.APP_NAME, "Android TV Remote")
        self.assertEqual(self.config.get("theme"), "dark")
        self.assertTrue(self.config.get("audio_forwarding"))

    def test_config_persistence(self):
        self.config.set("theme", "light")
        self.assertEqual(Config().get("theme"), "light")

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
