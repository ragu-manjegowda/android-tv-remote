# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import asyncio
import hashlib
import ipaddress
import os
import secrets
import socket
import ssl
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from google.protobuf.message import DecodeError
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal

from android_tv_remote.backends import shield_protocol as wire


def _identity(cert, key):
    return cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _bootstrap(common_name="Desktop Trackpad"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return _identity(cert, key)


def _context(identity):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with tempfile.TemporaryDirectory() as directory:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as output:
            output.write(identity)
            pem = output.name
        context.load_cert_chain(pem)
    return context


class ShieldMouse(QObject):
    ready = pyqtSignal()
    failed = pyqtSignal(str)
    pairingNeeded = pyqtSignal()
    pinRequested = pyqtSignal()

    def __init__(self, keys_dir, parent=None):
        super().__init__(parent)
        self.keys_dir = Path(keys_dir)
        self.task = self.writer = self.pin = None
        self.active = False
        self.buttons = self.delta_x = self.delta_y = 0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.setInterval(8)
        self.timer.timeout.connect(self._flush_motion)

    def start(self, host, port=8987):
        self.host, self.port = str(ipaddress.ip_address(host)), port
        self.record = self.keys_dir / "shield-trackpad" / (self.host + ".pem")
        if self.record.is_file():
            self.task = asyncio.create_task(self._run(False))
        else:
            self.pairingNeeded.emit()

    def request_pairing(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run(True))

    def submit_pin(self, code):
        if self.pin is not None and not self.pin.done():
            self.pin.set_result(code)

    def _save(self, fingerprint, identity):
        self.record.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        output = tempfile.NamedTemporaryFile(dir=self.record.parent, delete=False)
        try:
            with output:
                output.write(b"# " + fingerprint.encode("ascii") + b"\n" + identity)
            os.replace(output.name, self.record)
        finally:
            Path(output.name).unlink(missing_ok=True)

    async def _login(self, identity, expected):
        reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(
                self.host,
                self.port,
                ssl=_context(identity),
                server_hostname=self.host,
            ),
            12,
        )
        peer = self.writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        fingerprint = hashlib.sha256(peer).hexdigest()
        if expected is not None and not secrets.compare_digest(expected, fingerprint):
            raise ValueError(
                "Shield identity changed. Verify the TV before forgetting its trackpad pairing in Settings."
            )
        tcp = self.writer.get_extra_info("socket")
        tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        tcp.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16384)
        self.writer.write(
            wire.packet(
                wire.HANDSHAKE,
                wire.Hello(command=1, name="Desktop Trackpad", os=1, capabilities=1),
            )
        )
        access = wire.Access.FromString(await wire.wait_auth(reader, wire.ACCESS))
        return reader, fingerprint, access.level

    async def _pair(self, expected):
        identity = await asyncio.get_running_loop().run_in_executor(None, _bootstrap)
        reader, fingerprint, _ = await self._login(identity, expected)
        self.writer.write(wire.packet(wire.AUTH, wire.Auth(command=wire.REQUEST_PIN)))
        await wire.wait_auth(reader, wire.PIN_CHALLENGE)
        self.pin = asyncio.get_running_loop().create_future()
        self.pinRequested.emit()
        code = await asyncio.wait_for(self.pin, 90)
        if not (0 < len(code) <= 16 and code.isascii() and code.isalnum()):
            raise ValueError("Enter the PIN exactly as shown on the Shield.")
        pin = wire.Pin(code=code, device=secrets.token_hex(8))
        self.writer.write(
            wire.packet(
                wire.AUTH,
                wire.Auth(command=wire.SUBMIT_PIN, detail=pin.SerializeToString()),
            )
        )
        result = wire.PairResult.FromString(
            await wire.wait_auth(reader, wire.PAIR_RESULT)
        )
        if result.result != 1:
            raise ValueError("The Shield rejected the PIN. Pair again for a new code.")
        identity = _identity(
            x509.load_der_x509_certificate(result.cert),
            serialization.load_der_private_key(result.key, None),
        )
        self._close_socket()
        return fingerprint, identity

    async def _run(self, pair):
        try:
            fingerprint = identity = None
            if self.record.is_file():
                header, identity = self.record.read_bytes().split(b"\n", 1)
                if not header.startswith(b"# ") or len(header) != 66:
                    raise ValueError(
                        "Invalid saved trackpad identity. Forget its pairing in Settings."
                    )
                fingerprint = header[2:].decode("ascii")
            if pair:
                fingerprint, identity = await self._pair(fingerprint)
            reader, fingerprint, level = await self._login(identity, fingerprint)
            if level != 1000:
                if pair:
                    raise ValueError("The Shield did not grant mouse access.")
                self.pairingNeeded.emit()
                return
            if pair:
                self._save(fingerprint, identity)
            self.writer.write(
                wire.mouse_packet(wire.RELATIVE, -127, 127, request=wire.SET_RANGE)
            )
            self.active = True
            self.ready.emit()
            while True:
                service, body = await wire.read_packet(reader)
                if service == wire.AUTH:
                    auth = wire.Auth.FromString(body)
                    if (
                        auth.command == wire.ACCESS
                        and wire.Access.FromString(auth.detail).level != 1000
                    ):
                        raise ValueError(
                            "The Shield revoked trackpad access. Reconnect to pair again."
                        )
        except asyncio.TimeoutError:
            self.failed.emit(
                "The Shield timed out. Check the LAN connection and try again."
            )
        except (OSError, ValueError, EOFError, DecodeError) as error:
            if isinstance(error, EOFError):
                message = "The Shield closed the trackpad connection."
            else:
                message = str(error)
            self.failed.emit(message)
        finally:
            self.pin = None
            self._close_socket()

    def _close_socket(self):
        self.active = False
        self.timer.stop()
        self.buttons = self.delta_x = self.delta_y = 0
        if self.writer is not None:
            self.writer.close()
            self.writer = None

    def close(self):
        if (
            self.task is not None
            and not self.task.done()
            and not self.task.cancelling()
        ):
            self.task.cancel()
        self._close_socket()
        return self.task

    def _send(self, data):
        try:
            if self.writer.transport.get_write_buffer_size() > 8192:
                raise ConnectionError(
                    "The trackpad connection stalled. Reconnect to discard delayed input."
                )
            self.writer.write(data)
        except (OSError, RuntimeError) as error:
            self.close()
            self.failed.emit(str(error))

    def _flush_motion(self, force=False):
        self.timer.stop()
        if self.active and (self.delta_x or self.delta_y):
            if not force and self.writer.transport.get_write_buffer_size() > 1024:
                self.timer.start()
                return
            self._send(wire.mouse_packet(wire.RELATIVE, self.delta_x, self.delta_y))
            self.delta_x = self.delta_y = 0

    def report(self, buttons, delta_x=0, delta_y=0, wheel=0):
        if not self.active:
            return
        if buttons != self.buttons or wheel:
            self._flush_motion(force=True)
            for mask, code in ((1, 272), (2, 273), (4, 274)):
                if self.active and (buttons ^ self.buttons) & mask:
                    self._send(
                        wire.mouse_packet(
                            wire.BUTTON, code, state=1 if buttons & mask else 2
                        )
                    )
            if not self.active:
                return
            self.buttons = buttons
            if wheel:
                self._send(wire.mouse_packet(wire.WHEEL, 0, wheel))
        if self.active and (delta_x or delta_y):
            self.delta_x = max(-32767, min(32767, self.delta_x + delta_x))
            self.delta_y = max(-32767, min(32767, self.delta_y + delta_y))
            if not self.timer.isActive():
                self.timer.start()
