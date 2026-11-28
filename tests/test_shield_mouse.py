# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import asyncio
import hashlib
import ssl
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_pem_private_key,
)

from android_tv_remote.backends import shield_protocol as wire
from android_tv_remote.backends.shield_mouse import ShieldMouse, _bootstrap


class TestShieldSession(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.bootstrap_identity = _bootstrap()
        cls.issued_identity = _bootstrap("Paired test client")
        cls.tv_identity = _bootstrap("Test Shield")

    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        tv = self.root / "tv.pem"
        tv.write_bytes(self.tv_identity)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tv)
        for identity in (self.bootstrap_identity, self.issued_identity):
            context.load_verify_locations(
                cadata=x509.load_pem_x509_certificate(identity)
                .public_bytes(Encoding.PEM)
                .decode()
            )
        context.verify_mode = ssl.CERT_REQUIRED
        self.received = asyncio.Queue()
        self.logins = []
        server = await asyncio.start_server(self.serve, "127.0.0.1", 0, ssl=context)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.port = server.sockets[0].getsockname()[1]
        bootstrap = patch(
            "android_tv_remote.backends.shield_mouse._bootstrap",
            return_value=self.bootstrap_identity,
        )
        bootstrap.start()
        self.addCleanup(bootstrap.stop)
        self.mouse = ShieldMouse(self.root)
        self.mouse.timer = Mock()
        self.addAsyncCleanup(self.stop_mouse)
        self.ready = asyncio.Event()
        self.mouse.ready.connect(self.ready.set)
        self.errors = []
        self.mouse.failed.connect(self.errors.append)
        self.mouse.start("127.0.0.1", self.port)

    async def stop_mouse(self):
        self.mouse.close()
        if self.mouse.task is not None:
            with suppress(asyncio.CancelledError):
                await self.mouse.task

    async def serve(self, reader, writer):
        def auth(command, detail=b""):
            return (
                wire.packet(wire.AUTH, wire.Auth(command=command, detail=detail))
                + b"\x18\x0a"
            )

        try:
            peer = writer.get_extra_info("ssl_object").getpeercert(True)
            issued = x509.load_pem_x509_certificate(self.issued_identity).public_bytes(
                Encoding.DER
            )
            service, hello = await wire.read_packet(reader)
            self.assertEqual(
                (service, wire.Hello.FromString(hello).capabilities),
                (wire.HANDSHAKE, 1),
            )
            paired = peer == issued
            self.logins.append(paired)
            writer.write(
                auth(
                    wire.ACCESS,
                    wire.Access(level=1000 if paired else 1).SerializeToString(),
                )
            )
            if not paired:
                _, data = await wire.read_packet(reader)
                self.assertEqual(wire.Auth.FromString(data).command, wire.REQUEST_PIN)
                writer.write(auth(wire.PIN_CHALLENGE))
                _, data = await wire.read_packet(reader)
                request = wire.Auth.FromString(data)
                self.assertEqual(request.command, wire.SUBMIT_PIN)
                if wire.Pin.FromString(request.detail).code == "051827":
                    key = load_pem_private_key(
                        self.issued_identity.split(b"-----END CERTIFICATE-----")[1],
                        None,
                    )
                    result = wire.PairResult(
                        result=1,
                        cert=issued,
                        key=key.private_bytes(
                            Encoding.DER, PrivateFormat.PKCS8, NoEncryption()
                        ),
                    )
                else:
                    result = wire.PairResult(result=2)
                reply = auth(wire.PAIR_RESULT, result.SerializeToString())
                for offset in range(0, len(reply), 13):
                    writer.write(reply[offset : offset + 13])
                    await asyncio.sleep(0)
            else:
                while True:
                    service, body = await wire.read_packet(reader)
                    self.assertEqual(service, wire.VIRTUAL_INPUT)
                    self.received.put_nowait(wire.Mouse.FromString(body))
        except (EOFError, ConnectionError):
            pass
        finally:
            writer.close()

    async def pair(self, pin):
        self.mouse.pinRequested.connect(lambda: self.mouse.submit_pin(pin))
        self.mouse.request_pairing()
        waiter = asyncio.create_task(self.ready.wait())
        try:
            done, _ = await asyncio.wait(
                [waiter, self.mouse.task],
                timeout=4,
                return_when=asyncio.FIRST_COMPLETED,
            )
            self.assertTrue(done, "pairing stalled")
            if self.mouse.task in done:
                await self.mouse.task
        finally:
            waiter.cancel()

    async def test_pair_move_and_reconnect(self):
        await self.pair("051827")
        self.assertTrue(self.ready.is_set(), self.errors)
        self.assertEqual(self.logins, [False, True])
        self.assertEqual(self.mouse.record.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.errors)
        for _ in range(6):
            self.mouse.report(0, 2, -1)
        self.mouse.report(1)
        self.mouse.report(0)
        self.mouse.report(2)
        self.mouse.report(0)
        self.mouse.report(0, wheel=-1)
        messages = [await asyncio.wait_for(self.received.get(), 1) for _ in range(7)]
        self.assertEqual(
            [(msg.request, msg.input, msg.state, list(msg.values)) for msg in messages],
            [
                (12, 20, 0, [-127, 127]),
                (20, 20, 0, [12, -6]),
                (20, 10, 1, [272]),
                (20, 10, 2, [272]),
                (20, 10, 1, [273]),
                (20, 10, 2, [273]),
                (20, 22, 0, [0, -1]),
            ],
        )
        await self.stop_mouse()
        self.ready.clear()
        self.mouse.start("127.0.0.1", self.port)
        await asyncio.wait_for(self.ready.wait(), 2)
        self.assertEqual(self.logins, [False, True, True])

    async def test_wrong_pin_does_not_save_credentials(self):
        await self.pair("111111")
        self.assertFalse(self.mouse.active)
        self.assertFalse(self.mouse.record.exists())
        self.assertIn("rejected", self.errors[0])

    async def test_changed_shield_is_rejected_before_login(self):
        self.mouse._save(
            hashlib.sha256(b"different TV").hexdigest(), self.issued_identity
        )
        self.mouse.start("127.0.0.1", self.port)
        await asyncio.wait_for(self.mouse.task, 2)
        self.assertIn("identity changed", self.errors[0])
        self.assertEqual(self.logins, [])
