"""BLE transport shared by the config flow probe and the coordinator."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, Final

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.core import HomeAssistant

from .const import CONNECT_TIMEOUT
from .protocol import (
    ACK_SUCCESS,
    CHARACTERISTIC_UUID,
    CHARACTERISTIC_UUID_NOTIFY_FALLBACK,
    CMD_CELL_INFO,
    CMD_DEVICE_INFO,
    FRAME_CELL_DATA,
    FRAME_DEVICE_INFO,
    FRAME_SETTINGS,
    CellData,
    DeviceInfo,
    FrameAssembler,
    Settings,
    build_command,
    decode_cell_data,
    decode_device_info,
    decode_settings,
    find_acknowledgements,
    frame_type,
    normalize_password,
)

_LOGGER = logging.getLogger(__name__)

# The BMS answers every command with this frame type.
ACK_TIMEOUT: Final = 5.0
# Exactly one connection per call: every attempt makes the BMS beep, so the
# coordinator decides how often it is tried.
CONNECT_ATTEMPTS: Final = 1
CONNECT_RETRY_DELAY: Final = 4.0
CONNECT_MAX_ATTEMPTS: Final = 1


def _uuid_matches(uuid: str, expected: str) -> bool:
    """Compare a GATT UUID with the expected 128 bit form."""
    return uuid.lower() in (expected, expected[4:8])


class JkBmsTransport:
    """One BLE link to a JK BMS, including the frame handling.

    The BMS answers ``0x97`` with the device info frame and ``0x96`` with the
    settings frame followed by a stream of cell data frames. Commands are
    acknowledged with a 20 byte frame (register ``0xC8``).
    """

    def __init__(self) -> None:
        """Initialize the transport."""
        self._client: BleakClientWithServiceCache | None = None
        self._write_uuid: str | None = None
        self._notify_uuid: str | None = None
        self._assembler = FrameAssembler()
        self._last_frame = b""
        self.on_cell_data: Callable[[CellData], None] | None = None
        self.on_settings: Callable[[Settings], None] | None = None
        self.on_device_info: Callable[[DeviceInfo], None] | None = None
        # True when the last link delivered data (a real connection, not a
        # dead end that only made the BMS beep).
        self.last_link_had_data = False
        self._frames = 0

    @property
    def connected(self) -> bool:
        """Return True while the link is up."""
        client = self._client
        return client is not None and client.is_connected

    @property
    def checksum_errors(self) -> int:
        """Return the number of discarded frames."""
        return self._assembler.checksum_errors

    @property
    def frames(self) -> int:
        """Return the number of complete frames of the last link."""
        return self._frames

    @property
    def last_frame(self) -> bytes:
        """Return the raw bytes of the last complete frame."""
        return self._last_frame

    async def async_connect(
        self,
        ble_device: BLEDevice,
        name: str | None = None,
        disconnected_callback: Callable[[Any], None] | None = None,
        refresh_device: Callable[[], BLEDevice | None] | None = None,
    ) -> None:
        """Connect, subscribe to the data characteristic and start the stream.

        ``refresh_device`` is kept for the coordinator but not used for retries:
        every connection makes the BMS beep, so there is exactly one attempt per
        call.
        """
        if self.connected:
            return
        # The BMS accepts one central only: when the JK app or another
        # integration still holds the link, BlueZ answers with "Unlikely Error"
        # or the attempt times out. The retry helper covers short dropouts on
        # its own, the outer loop covers a transient "Unlikely Error" of the
        # GATT layer on the first access.
        last_error: Exception = BleakError("Connection failed")
        for attempt in range(CONNECT_ATTEMPTS):
            try:
                self._client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    name or ble_device.address,
                    max_attempts=CONNECT_MAX_ATTEMPTS,
                    disconnected_callback=disconnected_callback,
                    use_services_cache=True,
                    timeout=CONNECT_TIMEOUT,
                )
                break
            except (BleakError, TimeoutError) as err:
                last_error = err
                _LOGGER.debug(
                    "Connect attempt %d/%d failed: %r",
                    attempt + 1,
                    CONNECT_ATTEMPTS,
                    err,
                )
                if attempt + 1 < CONNECT_ATTEMPTS:
                    await asyncio.sleep(CONNECT_RETRY_DELAY)
        else:
            raise last_error
        self._assembler.reset()
        self._frames = 0
        await self._async_subscribe()
        await self.async_send(CMD_DEVICE_INFO)
        await self.async_send(CMD_CELL_INFO)

    async def _async_subscribe(self) -> None:
        """Find the data characteristic and enable notifications."""
        client = self._client
        if client is None:
            raise BleakError("Not connected")
        write_uuid: str | None = None
        notify_uuid: str | None = None
        for service in client.services:
            for characteristic in service.characteristics:
                if _uuid_matches(characteristic.uuid, CHARACTERISTIC_UUID):
                    if (
                        "write" in characteristic.properties
                        or "write-without-response" in characteristic.properties
                    ) and write_uuid is None:
                        write_uuid = characteristic.uuid
                    if (
                        "notify" in characteristic.properties
                        or "indicate" in characteristic.properties
                    ):
                        notify_uuid = characteristic.uuid
                elif (
                    _uuid_matches(
                        characteristic.uuid, CHARACTERISTIC_UUID_NOTIFY_FALLBACK
                    )
                    and "notify" in characteristic.properties
                ):
                    notify_uuid = notify_uuid or characteristic.uuid
        if write_uuid is None or notify_uuid is None:
            raise BleakError("JK BMS characteristic FFE1 not found")
        self._write_uuid = write_uuid
        self._notify_uuid = notify_uuid
        _LOGGER.debug("Subscribed to %s, writing via %s", notify_uuid, write_uuid)
        await client.start_notify(notify_uuid, self._handle_notification)

    async def async_send(self, register: int, value: int = 0, length: int = 0) -> None:
        """Write one command frame."""
        client = self._client
        if client is None or self._write_uuid is None:
            raise BleakError("Not connected")
        # The BMS needs a write with response; without it the firmware ignores
        # the command (seen with a write-only characteristic).
        try:
            await client.write_gatt_char(
                self._write_uuid, build_command(register, value, length), response=True
            )
        except BleakError as err:
            _LOGGER.debug("Write with response failed, retrying without: %r", err)
            await client.write_gatt_char(
                self._write_uuid,
                build_command(register, value, length),
                response=False,
            )

    async def async_send_with_ack(
        self,
        register: int,
        value: int = 0,
        length: int = 0,
        ack_timeout: float = ACK_TIMEOUT,
        *,
        accepted: tuple[int, ...] = (ACK_SUCCESS,),
    ) -> bool:
        """Write a register and return True if the BMS acknowledged success.

        A settings write must arrive while the BMS is not answering a 0x96
        query, otherwise it is acknowledged but dropped. The settings frame
        that follows is the real confirmation and is checked by the caller.
        ``accepted`` names the status bytes that count as success: the clock
        command (0x6C) is answered with a different status on some firmware.
        """
        self._ack_queue = asyncio.Queue()
        await self.async_send(register, value, length)
        try:
            async with asyncio.timeout(ack_timeout):
                status = await self._ack_queue.get()
        except TimeoutError:
            _LOGGER.debug("Register 0x%02X was not acknowledged", register)
            return False
        if status not in accepted:
            _LOGGER.debug(
                "Register 0x%02X was rejected (status 0x%02X)", register, status
            )
            return False
        return True

    async def async_disconnect(self) -> None:
        """Stop notifications and disconnect."""
        client = self._client
        self._client = None
        if client is None:
            return
        try:
            if self._notify_uuid and client.is_connected:
                await client.stop_notify(self._notify_uuid)
            await client.disconnect()
        except BleakError as err:
            _LOGGER.debug("Error while disconnecting: %s", err)

    @property
    def _ack_queue(self) -> asyncio.Queue[int]:
        queue = getattr(self, "_ack_waiters", None)
        if queue is None:
            queue = asyncio.Queue()
            self._ack_waiters = queue
        return queue

    @_ack_queue.setter
    def _ack_queue(self, queue: asyncio.Queue[int]) -> None:
        self._ack_waiters = queue

    def _handle_notification(self, _sender: Any, data: bytearray) -> None:
        """Decode notification data."""
        # Acknowledgements are 20 byte frames that share the notification with
        # other bytes: read them from the raw chunk, the assembler only knows
        # the 300 byte measurement frames.
        for status, _payload in find_acknowledgements(data):
            self._ack_queue.put_nowait(status)
        for frame in self._assembler.feed(data):
            self._last_frame = frame
            self._frames += 1
            kind = frame_type(frame)
            if kind == FRAME_CELL_DATA:
                if self.on_cell_data is not None:
                    self.on_cell_data(decode_cell_data(frame))
            elif kind == FRAME_SETTINGS:
                if self.on_settings is not None:
                    self.on_settings(decode_settings(frame))
            elif kind == FRAME_DEVICE_INFO:
                if self.on_device_info is not None:
                    self.on_device_info(decode_device_info(frame))
            else:
                _LOGGER.debug("Unknown frame type 0x%02X", kind)


class ProbeTransport(JkBmsTransport):
    """Transport used by the config flow to identify a device."""

    def __init__(self, password: str | None = None) -> None:
        """Initialize and capture the device info frame."""
        super().__init__()
        self.password = password
        self.password_matches: bool | None = None
        self.device_info: DeviceInfo | None = None
        self._done = asyncio.Event()
        self.on_device_info = self._store_device_info

    def _store_device_info(self, info: DeviceInfo) -> None:
        self.device_info = info
        self.password_matches: bool | None = None
        if self.password and info.settings_password:
            self.password_matches = normalize_password(self.password) == (
                info.settings_password
            )
        self._done.set()

    async def async_probe(
        self, hass: HomeAssistant, ble_device: BLEDevice, name: str | None
    ) -> None:
        """Connect and wait for the identification frame."""
        await self.async_connect(ble_device, name)
        await self._done.wait()
