# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import logging

from android_tv_remote.core.logging import app_logging


def main():
    with app_logging():
        try:
            from android_tv_remote.ui.app import main as run_ui

            run_ui()
        except Exception:
            logging.getLogger("android_tv_remote").exception(
                "Remote stopped unexpectedly"
            )
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
