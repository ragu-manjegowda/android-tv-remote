# Copyright (c) 2025 Rex Ackermann. All rights reserved.
# Modified by Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.
import json
import logging
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile

logger = logging.getLogger(__name__)

_RETIRED = {
    "theme",
    "screen_mirroring",
    "audio_forwarding",
    "input",
    "scrcpy_path",
}


def _merge_defaults(saved, defaults):
    merged = saved.copy()
    for key, value in defaults.items():
        if key not in saved:
            merged[key] = deepcopy(value)
        elif isinstance(value, dict) and isinstance(saved[key], dict):
            merged[key] = _merge_defaults(saved[key], value)
    return merged


class Config:
    APP_NAME = "Android TV Remote"
    CONFIG_DIR = Path.home() / ".config" / "android-tv-remote"
    CONFIG_FILE = CONFIG_DIR / "config.json"
    KEYS_DIR = CONFIG_DIR / "keys"
    DEFAULT_CONFIG = json.loads(
        Path(__file__).with_suffix(".json").read_text(encoding="utf-8")
    )

    def __init__(self):
        self.KEYS_DIR.mkdir(parents=True, exist_ok=True)
        self.settings = deepcopy(self.DEFAULT_CONFIG)
        try:
            with self.CONFIG_FILE.open(encoding="utf-8") as source:
                saved = json.load(source)
        except FileNotFoundError:
            self.save_config()
            return
        except (OSError, ValueError) as error:
            logger.warning("Cannot read %s: %s", self.CONFIG_FILE, error)
            return
        if not isinstance(saved, dict):
            logger.warning("Expected a JSON object in %s", self.CONFIG_FILE)
            return

        self.settings = _merge_defaults(
            {name: value for name, value in saved.items() if name not in _RETIRED},
            self.DEFAULT_CONFIG,
        )
        if self.settings != saved:
            self.save_config()

    def save_config(self):
        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.CONFIG_DIR, delete=False
            ) as target:
                temporary = Path(target.name)
                json.dump(self.settings, target, indent=4)
                target.write("\n")
            temporary.replace(self.CONFIG_FILE)
        except OSError as error:
            logger.warning("Cannot save %s: %s", self.CONFIG_FILE, error)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def get(self, key, default=None):
        return self.settings.get(key, default)

    def set(self, key, value):
        if key not in self.DEFAULT_CONFIG:
            raise KeyError(key)
        self.settings[key] = value
        self.save_config()


cfg = Config()
