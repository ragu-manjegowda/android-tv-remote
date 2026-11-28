# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import json
import re
import struct

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal


class AdbMouse(QObject):
    ready = pyqtSignal()
    failed = pyqtSignal(str)
    name = "Android TV Remote Mouse"
    descriptor = bytes.fromhex(
        "05 01 09 02 a1 01 09 01 a1 00 "
        "05 09 19 01 29 03 15 00 25 01 75 01 95 03 81 02 "
        "75 05 95 01 81 03 "
        "05 01 09 30 09 31 16 01 80 26 ff 7f 75 10 95 02 81 06 "
        "09 38 15 81 25 7f 75 08 95 01 81 06 c0 c0"
    )

    def __init__(self, adb_path, parent=None):
        super().__init__(parent)
        self.adb_path = adb_path
        self.phase = "idle"
        self.hid = QProcess(self)
        self.probe = QProcess(self)
        for process in (self.hid, self.probe):
            process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            process.errorOccurred.connect(self._process_error)
        self.hid.started.connect(self._register)
        self.hid.finished.connect(self._hid_finished)
        self.probe.finished.connect(self._probe_finished)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._check_mouse)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self._timed_out)

    def start(self, host):
        self.serial = f"{host}:5555"
        self.phase = "connect"
        self.timeout.start(12000)
        self.probe.start(self.adb_path, ["connect", self.serial])

    def _probe_finished(self, code, status):
        output = bytes(self.probe.readAllStandardOutput()).decode(errors="replace")
        if self.phase == "connect":
            if code or "connected to " not in output.lower():
                self._fail(
                    "Enable Network debugging on the Shield and approve this computer. "
                    + output.strip()
                )
                return
            self.phase = "register"
            self.timeout.start(30000)
            self.hid.start(
                self.adb_path, ["-s", self.serial, "shell", "-T", "hid", "-"]
            )
        elif self.phase == "register":
            if code:
                self._fail(
                    output.strip() or "Could not check the Shield's input devices."
                )
            elif re.search(
                r'^\s*name:\s*"' + re.escape(self.name) + r'"\s*$',
                output,
                re.MULTILINE,
            ):
                self.timeout.stop()
                self.phase = "ready"
                self.ready.emit()
            else:
                self.retry.start(350)

    def _register(self):
        self._write(
            {
                "command": "register",
                "name": self.name,
                "vid": 0,
                "pid": 1,
                "bus": "usb",
                "descriptor": list(self.descriptor),
            }
        )
        self.retry.start(350)

    def _check_mouse(self):
        if self.phase == "register":
            self.probe.start(
                self.adb_path, ["-s", self.serial, "shell", "getevent", "-p"]
            )

    def _write(self, command):
        self.hid.write((json.dumps(dict(id=1, **command)) + "\n").encode())

    def report(self, buttons, delta_x=0, delta_y=0, wheel=0):
        if self.phase == "ready":
            data = struct.pack(
                "<Bhhb",
                buttons,
                max(-32767, min(32767, delta_x)),
                max(-32767, min(32767, delta_y)),
                max(-127, min(127, wheel)),
            )
            self._write({"command": "report", "report": list(data)})

    def _hid_finished(self, code, status):
        detail = (
            bytes(self.hid.readAllStandardOutput()).decode(errors="replace").strip()
        )
        self._fail(detail or "The Shield closed the mouse connection.")

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._fail(
                f"Could not start ADB ({self.adb_path}). Check the adb_path setting."
            )

    def _timed_out(self):
        if self.phase == "connect":
            self._fail(
                "Enable Network debugging on the Shield and approve this computer."
            )
        else:
            self._fail(
                "Timed out waiting for the TV mouse. Check the TV connection and Network debugging, then retry."
            )

    def _fail(self, message):
        if self.phase != "idle":
            self.close()
            self.failed.emit(message)

    def close(self):
        self.phase = "idle"
        self.timeout.stop()
        self.retry.stop()
        self.hid.closeWriteChannel()
        if (
            self.hid.state() != QProcess.ProcessState.NotRunning
            and not self.hid.waitForFinished(250)
        ):
            self.hid.kill()
            self.hid.waitForFinished(1000)
        if self.probe.state() != QProcess.ProcessState.NotRunning:
            self.probe.kill()
            self.probe.waitForFinished(1000)
