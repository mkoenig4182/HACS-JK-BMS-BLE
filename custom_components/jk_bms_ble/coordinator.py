"""Connection and polling logic for the JK-BMS BLE integration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    async_ble_device_from_address,
    async_register_callback,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_INTERVAL,
    CONF_MODE,
    DEFAULT_INTERVAL,
    DEFAULT_MODE,
    DOMAIN,
    HANDSHAKE_TIMEOUT,
    MAX_RETRY_DELAY,
    MODE_INTERVAL,
    RETRY_DELAY,
    STALE_TIMEOUT_INTERVAL,
    STALE_TIMEOUT_PERSISTENT,
    WRITE_CONFIRM_TIMEOUT,
)
from .protocol import (
    CMD_CELL_INFO,
    CMD_DEVICE_INFO,
    REG_BALANCER_SWITCH,
    REG_CHARGING_SWITCH,
    REG_DISCHARGING_SWITCH,
    CellData,
    DeviceInfo,
    Settings,
)
from .transport import JkBmsTransport

_LOGGER = logging.getLogger(__name__)

type JkBmsConfigEntry = ConfigEntry[JkBmsCoordinator]

_WRITE_REGISTERS = (REG_CHARGING_SWITCH, REG_DISCHARGING_SWITCH, REG_BALANCER_SWITCH)


class JkBmsCoordinator(DataUpdateCoordinator[CellData | None]):
    """Keep one JK BMS connected and publish its measurements."""

    config_entry: JkBmsConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: JkBmsConfigEntry,
        address: str,
        name: str | None,
    ) -> None:
        """Initialize the coordinator."""
        mode = entry.options.get(CONF_MODE, DEFAULT_MODE)
        interval = entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL)
        self._persistent = mode != MODE_INTERVAL
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=None if self._persistent else timedelta(seconds=interval),
            always_update=False,
        )
        self.address = address
        self.device_name = name
        self.settings: Settings | None = None
        self.device_info: DeviceInfo | None = None
        self.data_available = False
        self.last_error: str | None = None
        self._transport = JkBmsTransport()
        self._transport.on_cell_data = self._handle_cell_data
        self._transport.on_settings = self._handle_settings
        self._transport.on_device_info = self._handle_device_info
        self._link_task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._switch_listeners: list[Callable[[], None]] = []
        self._info_listeners: list[Callable[[], None]] = []
        self._last_frame_at = 0.0
        self._unregister_scan: Callable[[], None] = async_register_callback(
            hass,
            callback(lambda service_info, change: None),
            {"address": address},
            BluetoothScanningMode.ACTIVE,
        )

    @property
    def persistent(self) -> bool:
        """Return True for the permanent connection mode."""
        return self._persistent

    @property
    def transport(self) -> JkBmsTransport:
        """Return the BLE transport (used by diagnostics)."""
        return self._transport

    # --------------------------------------------------------------- start ---
    async def async_start(self) -> None:
        """Start the background link and wait briefly for the first data."""
        self._stop.clear()
        self._link_task = self.config_entry.async_create_background_task(
            self.hass,
            self._async_link_loop(),
            f"{DOMAIN} link",
        )
        deadline = self.hass.loop.time() + HANDSHAKE_TIMEOUT
        while not self.data_available and self.hass.loop.time() < deadline:
            await asyncio.sleep(0.2)

    async def async_stop(self) -> None:
        """Stop the background link and disconnect."""
        self._stop.set()
        task = self._link_task
        self._link_task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except (TimeoutError, asyncio.CancelledError):
                pass
        self._unregister_scan()
        await self._transport.async_disconnect()

    # -------------------------------------------------------------- frames ---
    @callback
    def _handle_cell_data(self, data: CellData) -> None:
        self.data_available = True
        self.last_error = None
        self._last_frame_at = self.hass.loop.time()
        self.async_set_updated_data(data)

    @callback
    def _handle_settings(self, settings: Settings) -> None:
        self.settings = settings
        for listener in list(self._switch_listeners):
            listener()

    @callback
    def _handle_device_info(self, info: DeviceInfo) -> None:
        if self.device_info == info:
            return
        self.device_info = info
        for listener in list(self._info_listeners):
            listener()

    @callback
    def async_add_switch_listener(
        self,
        listener: Callable[[], None],
    ) -> Callable[[], None]:
        """Register a listener for new settings frames."""
        self._switch_listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._switch_listeners:
                self._switch_listeners.remove(listener)

        return remove

    @callback
    def async_add_info_listener(
        self,
        listener: Callable[[], None],
    ) -> Callable[[], None]:
        """Register a listener for new device info frames."""
        self._info_listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._info_listeners:
                self._info_listeners.remove(listener)

        return remove

    # ---------------------------------------------------------------- link ---
    async def _async_link_loop(self) -> None:
        """Connect, recover from errors and reconnect after a lost link."""
        delay = RETRY_DELAY
        while not self._stop.is_set():
            ble_device: BLEDevice | None = async_ble_device_from_address(
                self.hass,
                self.address,
                connectable=True,
            )
            if ble_device is None:
                self.last_error = "device not found"
                _LOGGER.debug("%s: not in reach", self.address)
            else:
                try:
                    await self._transport.async_connect(ble_device, self.device_name)
                except Exception as err:
                    self.last_error = f"{type(err).__name__}: {err}"
                    _LOGGER.debug("%s: connect failed: %s", self.address, err)
                else:
                    delay = RETRY_DELAY
                    _LOGGER.debug("%s: connected", self.address)
                    try:
                        await self._async_serve_connection()
                    finally:
                        await self._transport.async_disconnect()
                    self.last_error = "connection lost"
            await self._async_sleep(delay)
            delay = min(delay * 2, MAX_RETRY_DELAY)

    async def _async_sleep(self, delay: float) -> None:
        """Sleep, but wake up early on shutdown."""
        try:
            await asyncio.wait_for(self._stop.wait(), delay)
        except TimeoutError:
            pass

    async def _async_serve_connection(self) -> None:
        """Keep the stream alive until the link drops."""
        timeout = (
            STALE_TIMEOUT_PERSISTENT if self._persistent else STALE_TIMEOUT_INTERVAL
        )
        self._last_frame_at = self.hass.loop.time()
        refreshed = False
        while not self._stop.is_set() and self._transport.connected:
            await asyncio.sleep(1)
            if not self._transport.connected:
                return
            idle = self.hass.loop.time() - self._last_frame_at
            if idle > timeout:
                _LOGGER.debug("%s: no data for %.0fs, reconnecting", self.address, idle)
                return
            if idle > timeout / 3 and not refreshed:
                refreshed = True
                await self._async_send(CMD_CELL_INFO)

    async def _async_send(self, register: int, value: int = 0, length: int = 0) -> None:
        """Send one command frame, ignoring link errors."""
        try:
            await self._transport.async_send(register, value, length)
        except BleakError as err:
            _LOGGER.debug("%s: write failed: %s", self.address, err)

    async def _async_update_data(self) -> CellData | None:
        """Return the last frame (data is pushed, nothing is polled)."""
        return self.data

    # -------------------------------------------------------------- writes ---
    @callback
    def switch_state(self, register: int) -> bool | None:
        """Return the last known state of a switch register."""
        if self.settings is None:
            return None
        if register == REG_CHARGING_SWITCH:
            return self.settings.charging_switch
        if register == REG_DISCHARGING_SWITCH:
            return self.settings.discharging_switch
        if register == REG_BALANCER_SWITCH:
            return self.settings.balancer_switch
        return None

    async def async_write_switch(self, register: int, *, enabled: bool) -> None:
        """Write a switch register and wait until the BMS reports it back."""
        if register not in _WRITE_REGISTERS:
            raise HomeAssistantError(f"Unknown register 0x{register:02X}")
        if not self._transport.connected:
            raise HomeAssistantError(
                f"{self.device_name or self.address}: not connected",
            )
        if self.switch_state(register) is enabled:
            return
        await self._async_send(register, 1 if enabled else 0, 4)
        # The settings frame is only sent on request.
        await self._async_send(CMD_CELL_INFO)
        deadline = self.hass.loop.time() + WRITE_CONFIRM_TIMEOUT
        while self.hass.loop.time() < deadline:
            if not self._transport.connected:
                raise HomeAssistantError("Connection lost while writing")
            if self.switch_state(register) is enabled:
                return
            await asyncio.sleep(0.2)
        raise HomeAssistantError("The BMS did not confirm the change")

    async def async_refresh_details(self) -> None:
        """Request device info and settings, used by diagnostics."""
        if not self._transport.connected:
            return
        await self._async_send(CMD_DEVICE_INFO)
        await self._async_send(CMD_CELL_INFO)
