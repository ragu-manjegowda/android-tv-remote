# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import logging
import os
import sys
import unittest
from contextlib import redirect_stderr
from io import StringIO
from tempfile import TemporaryFile
from threading import Event, get_ident
from unittest.mock import Mock, patch

from android_tv_remote.__main__ import main
from android_tv_remote.core.logging import app_logging


class TestAppLogging(unittest.TestCase):
    def test_slow_sink_does_not_block_callers_and_exit_drains_queue(self):
        writing, release = Event(), Event()
        threads = []

        class DelayedOutput(StringIO):
            def write(self, message):
                threads.append(get_ident())
                writing.set()
                if not release.wait(5):
                    raise TimeoutError("caller blocked on logging")
                return super().write(message)

        class Argument:
            def __str__(self):
                threads.append(get_ident())
                return "formatted"

        stream = DelayedOutput()
        logger = logging.getLogger("remote.test")
        with app_logging(stream):
            try:
                logger.info("first %s", Argument())
                self.assertTrue(writing.wait(2))
                logger.error("second")
                self.assertEqual(stream.getvalue(), "")
            finally:
                release.set()
        self.assertEqual(len(threads), 3)
        self.assertEqual(len(set(threads)), 1)
        self.assertNotIn(get_ident(), threads)
        lines = stream.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("INFO - first formatted", lines[0])
        self.assertIn("ERROR - second", lines[1])

    def test_journal_priorities_apply_to_each_line_including_tracebacks(self):
        logger = logging.getLogger("remote.test")
        with TemporaryFile(mode="w+") as stream:
            stat = os.fstat(stream.fileno())
            journal = f"{stat.st_dev}:{stat.st_ino}"
            with (
                patch.dict(os.environ, JOURNAL_STREAM=journal),
                app_logging(stream),
            ):
                logger.info("connected")
                logger.warning("trackpad unavailable")
                try:
                    raise ValueError("bad connection")
                except ValueError:
                    logger.exception("connect failed")
            stream.seek(0)
            lines = stream.read().splitlines()
        self.assertEqual(
            lines[:2],
            [
                "<6>remote.test: connected",
                "<4>remote.test: trackpad unavailable",
            ],
        )
        self.assertGreater(len(lines), 3)
        self.assertTrue(all(line.startswith("<3>") for line in lines[2:]))
        self.assertIn("ValueError: bad connection", lines[-1])

    def test_redirected_stderr_does_not_get_journal_prefixes(self):
        with TemporaryFile(mode="w+") as stream:
            with (
                patch.dict(os.environ, JOURNAL_STREAM="0:0"),
                app_logging(stream),
            ):
                logging.getLogger("remote.test").error("not a journal stream")
            stream.seek(0)
            line = stream.read()
        self.assertFalse(line.startswith("<"))
        self.assertIn("ERROR - not a journal stream", line)

    def test_launcher_flushes_uncaught_startup_error_without_a_tv(self):
        ui = Mock()
        ui.main.side_effect = RuntimeError("synthetic startup failure")
        stream = StringIO()
        with (
            patch.dict(sys.modules, {"android_tv_remote.ui.app": ui}),
            redirect_stderr(stream),
        ):
            with self.assertRaises(SystemExit) as exit_status:
                main()
        self.assertEqual(exit_status.exception.code, 1)
        self.assertIn("ERROR - Remote stopped unexpectedly", stream.getvalue())
        self.assertIn("RuntimeError: synthetic startup failure", stream.getvalue())
