# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import logging
import os
import sys
from contextlib import contextmanager
from copy import copy
from logging.handlers import QueueHandler, QueueListener
from queue import SimpleQueue


class _ThreadQueueHandler(QueueHandler):
    def prepare(self, record):
        """Leave message and traceback formatting to the in-process listener."""
        return copy(record)


class _JournalFormatter(logging.Formatter):
    priorities = {
        "CRITICAL": 2,
        "ERROR": 3,
        "WARNING": 4,
        "INFO": 6,
        "DEBUG": 7,
    }

    def format(self, record):
        prefix = f"<{self.priorities.get(record.levelname, 5)}>"
        return prefix + super().format(record).replace("\n", "\n" + prefix)


def _is_journal_stream(stream):
    journal = os.environ.get("JOURNAL_STREAM")
    if not journal:
        return False
    try:
        stat = os.fstat(stream.fileno())
    except (AttributeError, OSError, ValueError):
        return False
    return journal == f"{stat.st_dev}:{stat.st_ino}"


@contextmanager
def app_logging(stream=None):
    """Write Python log records off the UI thread; drain them on normal exit."""
    stream = sys.stderr if stream is None else stream
    output = logging.StreamHandler(stream)
    if _is_journal_stream(stream):
        output.setFormatter(_JournalFormatter("%(name)s: %(message)s"))
    else:
        output.setFormatter(
            logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
        )

    records = SimpleQueue()
    handler = _ThreadQueueHandler(records)
    listener = QueueListener(records, output)
    root = logging.getLogger()
    old_level = root.level
    listener.start()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
        listener.stop()
        handler.close()
        output.close()
