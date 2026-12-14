"""Bluetooth connection handling for a JK BMS.

One connection at a time: the BMS refuses a second central while another one
is connected, so the vendor app has to be closed while Home Assistant talks to
it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    async_ble_device_from_address,
    async_register_callback,
)
from homeassistant.core import HomeAssistant, callback

from .const import CONNECT_TIMEOUT
from .protocol import (
    CHARACTERISTIC_UUID,
    CHARACTERISTIC_UUID_NOTIFY_FALLBACK,
    CMD_CELL_INFO,
    CMD_DEVICE_INFO,
    FRAME_CELL_DATA,
    FRAME_DEVICE_INFO,
    FRAME_SETTINGS,
    DeviceInfo,
    FrameAssembler,
    Settings,
    build_command,
    decode_cell_data,
    decode_device_info,
    decode_settings,
    frame_type,
)

_LOGGER = logging.getLogger(__name__)


def _uuid_matches(uuid: str, expected: str) -> bool:
    """Compare a GATT UUID with the expected 128 bit form."""
    return uuid.lower() in (expected, expected[4:8])


class JkBmsDevice:
    """A connected JK BMS that forwards decoded frames."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        name: str | None,
        on_cell_data: Callable[[Any], None],
        on_settings: Callable[[Settings], None],
        on_device_info: Callable[[DeviceInfo], None],
        on_disconnect: Callable[[], None],
    ) -> None:
        """Initialize the transport."""
        self.hass = hass
        self.address = address
        self.name = name
        self._on_cell_data = on_cell_data
        self._on_settings = on_settings
        self._on_device_info = on_device_info
        self._on_disconnect = on_disconnect
        self._client: BleakClientWithServiceCache | None = None
        self._notify_uuid: str | None = None
        self._write_uuid: str | None = None
        self._assembler = FrameAssembler()
        self.device_info: DeviceInfo | None = None

    @property
    def connected(self) -> bool:
        """Return True while the link is up."""
        return self._client is not None and self._client.is_connected

    @property
    def checksum_errors(self) -> int:
        """Return the number of discarded frames."""
        return self._assembler.checksum_errors

    async def async_connect(self) -> None:
        """Connect, subscribe to the data characteristic and start the stream."""
        if self.connected:
            return
        ble_device = async_ble_device_from_address(
            self.hass,
            self.address,
            connectable=True,
        )
        if ble_device is None:
            raise BleakError(f"Device {self.address} not found")
        self._client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            self.name or self.address,
            max_attempts=2,
            disconnected_callback=self._handle_disconnect,
            use_services_cache=False,
            timeout=CONNECT_TIMEOUT,
        )
        self._assembler.reset()
        await self._async_subscribe()
        await self.async_send_command(CMD_DEVICE_INFO)
        await self.async_send_command(CMD_CELL_INFO)

    async def _async_subscribe(self) -> None:
        """Locate the data characteristic and subscribe to notifications."""
        client = self._client
        assert client is not None
        write_uuid: str | None = None
        notify_uuid: str | None = None
        for service in client.services:
            for characteristic in service.characteristics:
                if _uuid_matches(characteristic.uuid, CHARACTERISTIC_UUID):
                    if "write" in characteristic.properties and write_uuid is None:
                        write_uuid = characteristic.uuid
                    if (
                        "notify" in characteristic.properties
                        or "indicate" in characteristic.properties
                    ):
                        notify_uuid = characteristic.uuid
                elif _uuid_matches(
                    characteristic.uuid,
                    CHARACTERISTIC_UUID_NOTIFY_FALLBACK,
                ) and ("notify" in characteristic.properties):
                    notify_uuid = notify_uuid or characteristic.uuid
        if write_uuid is None or notify_uuid is None:
            raise BleakError(
                "JK BMS data characteristic not found (service 0xFFE0 missing)",
            )
        self._write_uuid = write_uuid
        self._notify_uuid = notify_uuid
        await client.start_notify(notify_uuid, self._handle_notification)

    async def async_send_command(
        self, register: int, value: int = 0, length: int = 0
    ) -> None:
        """Write a command frame to the BMS."""
        if self._client is None or self._write_uuid is None:
            raise BleakError("Not connected")
        await self._client.write_gatt_char(
            self._write_uuid,
            build_command(register, value, length),
            response=False,
        )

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
            _LOGGER.debug("%s: error while disconnecting: %s", self.address, err)

    @callback
    def _handle_disconnect(self, _client: BleakClientWithServiceCache) -> None:
        _LOGGER.debug("%s: disconnected", self.address)
        self._client = None
        self._on_disconnect()

    @callback
    def _handle_notification(self, _sender: Any, data: bytearray) -> None:
        for frame in self._assembler.feed(data):
            kind = frame_type(frame)
            if kind == FRAME_CELL_DATA:
                self._on_cell_data(decode_cell_data(frame))
            elif kind == FRAME_SETTINGS:
                self._on_settings(decode_settings(frame))
            elif kind == FRAME_DEVICE_INFO:
                first = self.device_info is None
                self.device_info = decode_device_info(frame)
                if first:
                    self._on_device_info(self.device_info)
            else:
                _LOGGER.debug("%s: unknown frame type 0x%02X", self.address, kind)


class AdvertisementTracker:
    """Keep the bluetooth stack scanning for the BMS while it is in use.

    Without an active scan the latest advertisement ages out and connecting
    fails on sleepy devices, so a callback is registered for the address.
    """

    def __init__(self, hass: HomeAssistant, address: str) -> None:
        """Register the scan callback."""
        self._cancel = async_register_callback(
            hass,
            callback(lambda service_info, change: None),
            {"address": address},
            BluetoothScanningMode.ACTIVE,
            connectable=True,
        )

    @callback
    def async_stop(self) -> None:
        """Stop scanning for the address."""
        self._cancel()
