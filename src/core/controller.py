# Copyright (c) 2025 Rex Ackermann. All rights reserved.
# Modified by Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.
import asyncio
import logging
from pathlib import Path
from typing import Optional, Callable
from androidtvremote2 import AndroidTVRemote

from android_tv_remote.core.config import cfg

logger = logging.getLogger(__name__)

_KEYCODE_FULLSCREEN = 325


class AndroidTVController:
    """
    Manages connection and control of an Android TV using the Android TV Remote Protocol v2.
    """

    def __init__(self):
        self.client: Optional[AndroidTVRemote] = None
        self.ip_address: Optional[str] = None
        self.on_connect_callback: Optional[Callable] = None
        self.on_disconnect_callback: Optional[Callable] = None
        self.on_error_callback: Optional[Callable] = None
        self.is_connected = False
        self.connection_lock = asyncio.Lock()

        # Paths for keys
        self.cert_path = str(cfg.KEYS_DIR / "cert.pem")
        self.key_path = str(cfg.KEYS_DIR / "key.pem")

    async def connect(self, ip_address: str, wait_for_ready: bool = True) -> bool:
        """Connect to Android TV at the given IP."""
        if self.client and self.is_connected and self.ip_address == ip_address:
            return True

        async with self.connection_lock:
            self.ip_address = ip_address

            # 1. ALWAYS initialize/ensure client exists if we have an IP
            # This allows pairing (port 6467) to work even if 6466 is closed.
            if not self.client or self.ip_address != ip_address:
                logger.info("Initializing remote client for %s...", ip_address)
                self.client = AndroidTVRemote(
                    client_name="Linux TV Remote",
                    certfile=self.cert_path,
                    keyfile=self.key_path,
                    host=ip_address,
                )
                await self.client.async_generate_cert_if_missing()

            # 2. Diagnostic check for Remote Protocol (Port 6466)
            logger.info("Running network diagnostics (Port 6466) for %s...", ip_address)
            is_reachable = await self._check_port(ip_address, 6466)
            if not is_reachable:
                # We log it but if wait_for_ready=False (likely pairing flow), we might still want to return
                if wait_for_ready:
                    error_msg = f"Port 6466 is closed on {ip_address}. Is the TV on and on the same network?"
                    logger.error(error_msg)
                    if self.on_error_callback:
                        self.on_error_callback(error_msg)
                    return False
                else:
                    logger.info(
                        "Port 6466 closed but proceeding (likely for pairing/re-pair)..."
                    )
                    return True  # Returning True here is fine for pairing flow

            logger.info("Port 6466 is open. Connecting to %s...", ip_address)

            # Try to connect with retries
            for attempt in range(1, 3):
                try:
                    logger.info("Connection attempt %s to %s...", attempt, ip_address)
                    # Note: We already ensured self.client exists above.
                    # If it was already connected, we might need to disconnect first if it's a new attempt.
                    if attempt > 1:
                        await self._disconnect_internal()
                        self.client = AndroidTVRemote(
                            client_name="Linux TV Remote",
                            certfile=self.cert_path,
                            keyfile=self.key_path,
                            host=ip_address,
                        )

                    await self.client.async_generate_cert_if_missing()

                    ready_event = asyncio.Event()

                    def availability_callback(is_available):
                        logger.info("Availability signal: %s", is_available)
                        self.is_connected = is_available
                        if is_available:
                            ready_event.set()
                            if self.on_connect_callback:
                                self.on_connect_callback()
                        else:
                            if self.on_disconnect_callback:
                                self.on_disconnect_callback()

                    self.client.add_is_available_updated_callback(availability_callback)

                    await self.client.async_connect()

                    # Optimistic connection: the transport is up!
                    self.is_connected = True
                    if self.on_connect_callback:
                        self.on_connect_callback()

                    if not wait_for_ready:
                        logger.info(
                            "Connection transport established (pairing/fast mode)."
                        )
                        return True

                    # Handshake check (non-blocking for the return)
                    try:
                        logger.info("Waiting for TV handshake (attempt %s)...", attempt)
                        # Some TVs are very slow to send 'available', we'll wait a bit
                        # but we won't block the caller if they want to send keys immediately.
                        await asyncio.wait_for(ready_event.wait(), timeout=5.0)
                        logger.info("TV handshake complete.")
                    except asyncio.TimeoutError:
                        logger.warning(
                            "Handshake slow on attempt %s. Proceeding optimistically.",
                            attempt,
                        )

                    self.client.keep_reconnecting()
                    cfg.set("last_connected_device_ip", ip_address)
                    return True

                except Exception as e:
                    logger.error("Connect failed on attempt %s: %s", attempt, e)
                    self.is_connected = False
                    if attempt == 1:
                        await asyncio.sleep(1)
                        continue
                    if self.on_error_callback:
                        self.on_error_callback(str(e))
                    return False

            return False

    async def disconnect(self):
        """Disconnect from the current device."""
        async with self.connection_lock:
            await self._disconnect_internal()

    async def _disconnect_internal(self):
        """Internal disconnect logic (no lock)."""
        if self.client:
            logger.info("Disconnecting client...")
            self.client.disconnect()
            self.client = None
            self.is_connected = False

    async def start_pairing(self):
        """Start pairing process."""
        if not self.client:
            return
        await self.client.async_start_pairing()

    async def finish_pairing(self, code: str):
        """Submit pairing code."""
        if not self.client:
            return
        await self.client.async_finish_pairing(code)

        # Mark as paired in config
        if self.ip_address:
            self.mark_paired(self.ip_address)

    def is_paired(self, ip_address: str) -> bool:
        """Check if a device is known to be paired."""
        paired_list = cfg.get("paired_devices", [])
        return ip_address in paired_list

    def mark_paired(self, ip_address: str):
        """Mark a device as paired in config."""
        paired_list = cfg.get("paired_devices", [])
        if ip_address not in paired_list:
            paired_list.append(ip_address)
            cfg.set("paired_devices", paired_list)

    def send_key(self, key_code: str, direction: str = "SHORT"):
        """
        Send a key press.
        """
        if not self.client:
            logger.warning("Cannot send key %s: no client initialized", key_code)
            return

        logger.debug("Sending remote key %s", key_code)

        try:
            wire_key = _KEYCODE_FULLSCREEN if key_code == "FULLSCREEN" else key_code
            self.client.send_key_command(wire_key, direction)
        except Exception as e:
            logger.error("Failed to send key: %s", e)

    def send_text(self, text: str):
        """Send text input (keyboard forwarding)."""
        if not text or not self.client or not self.is_connected:
            return

        try:
            self.client.send_text(text)
        except Exception as error:
            logger.error("TV text input failed (%s)", type(error).__name__)
            if self.on_error_callback:
                self.on_error_callback("Could not send text to the TV.")

    async def launch_app(self, app_link: str):
        """Launch an app on Android TV."""
        if not self.client or not self.is_connected:
            return
        try:
            self.client.send_launch_app_command(app_link)
        except Exception as e:
            logger.error("Failed to launch app: %s", e)

    async def reset_keys(self):
        """Delete current keys to force a fresh pairing."""
        await self.disconnect()
        try:
            cert = Path(self.cert_path)
            key = Path(self.key_path)
            if cert.exists():
                cert.unlink()
            if key.exists():
                key.unlink()

            # Also clear paired devices list
            cfg.set("paired_devices", [])

            logger.info("Keys successfully reset.")
            return True
        except Exception as e:
            logger.error("Failed to reset keys: %s", e)
            return False

    async def _check_port(self, host: str, port: int, timeout: float = 3.0) -> bool:
        """Check if a TCP port is open."""
        try:
            conn = asyncio.open_connection(host, port)
            _, writer = await asyncio.wait_for(conn, timeout=timeout)
            writer.close()
            await writer.wait_closed()
            return True
        except (OSError, asyncio.TimeoutError):
            return False

    def stop_voice(self):
        pass
