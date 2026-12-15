"""Connection and polling logic for the JK-BMS BLE integration."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import timedelta

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .bt import async_ble_device, async_register_address_callback
from .const import (
    CONF_ADAPTER,
    CONF_INTERVAL,
    CONF_MARK_OFFLINE,
    CONF_MODE,
    CONF_OFFLINE_AFTER,
    CONF_PASSWORD,
    CONF_UPDATE_INTERVAL,
    DEFAULT_INTERVAL,
    DEFAULT_MARK_OFFLINE,
    DEFAULT_MODE,
    DEFAULT_OFFLINE_AFTER,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    ENERGY_MAX_GAP,
    ENERGY_SAVE_DELAY,
    HANDSHAKE_TIMEOUT,
    MAX_CONNECT_ATTEMPTS,
    MAX_RETRY_DELAY,
    MODE_INTERVAL,
    RETRY_DELAY,
    STALE_TIMEOUT_INTERVAL,
    STALE_TIMEOUT_PERSISTENT,
    WRITE_ATTEMPTS,
    WRITE_CONFIRM_TIMEOUT,
    WRITE_READBACK_DELAY,
    WRITE_SETTLE,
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
    normalize_password,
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
        self.adapter = entry.data.get(CONF_ADAPTER)
        self.device_name = name
        # The title the entry had when this coordinator was created; a changed
        # title is a new name, not a reason to reload (see the update listener).
        self.config_title: str | None = entry.title
        self.settings: Settings | None = None
        self.device_info: DeviceInfo | None = None
        self._mark_offline = bool(
            entry.options.get(CONF_MARK_OFFLINE, DEFAULT_MARK_OFFLINE)
        )
        self._offline_after = self._offline_seconds(mode, interval)
        # Publish at most every N seconds: the BMS pushes a frame per second
        # and every frame would be a recorder entry (0 = publish every frame).
        self._publish_interval = self._interval_option(entry)
        self._publish_timer: asyncio.TimerHandle | None = None
        self._last_publish = 0.0
        self._pending_data: CellData | None = None
        # Energy counters (kWh) integrated from the power of the frames.
        self.energy_charged = 0.0
        self.energy_discharged = 0.0
        self._energy_last_at: float | None = None
        self._energy_store: Store[dict[str, float]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.energy"
        )
        self._available = False
        self._offline_timer: asyncio.TimerHandle | None = None
        self.last_data_at: float | None = None
        self.last_error: str | None = None
        self._password = normalize_password(entry.options.get(CONF_PASSWORD))
        self._transport = JkBmsTransport()
        self._transport.on_cell_data = self._handle_cell_data
        self._transport.on_settings = self._handle_settings
        self._transport.on_device_info = self._handle_device_info
        self._link_task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._switch_listeners: list[Callable[[], None]] = []
        self._info_listeners: list[Callable[[], None]] = []
        self._last_frame_at = 0.0
        self._last_query_at: float | None = None
        self._connect_failures = 0
        self.connect_count = 0
        self.frame_count = 0
        self._unregister_scan: Callable[[], None] = async_register_address_callback(
            hass,
            callback(lambda service_info, change: None),
            address,
            BluetoothScanningMode.ACTIVE,
        )

    @property
    def available(self) -> bool:
        """Return True while the BMS delivers fresh data."""
        return self._available

    @property
    def data_available(self) -> bool:
        """Return True while the BMS delivers fresh data."""
        return self._available

    @property
    def offline_after(self) -> float:
        """Return the seconds without data after which the BMS is offline."""
        return self._offline_after

    def _interval_option(self, entry: ConfigEntry) -> float:
        """Return the configured update interval in seconds."""
        try:
            value = float(
                entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
            )
        except (TypeError, ValueError):
            return float(DEFAULT_UPDATE_INTERVAL)
        return max(0.0, value)

    def _offline_seconds(self, mode: str, interval: int) -> float:
        """Return the grace period; an interval mode needs at least two polls."""
        minutes = int(
            self.config_entry.options.get(CONF_OFFLINE_AFTER, DEFAULT_OFFLINE_AFTER)
        )
        if mode == MODE_INTERVAL:
            return max(
                minutes * 60,
                interval * 2 + STALE_TIMEOUT_INTERVAL,
            )
        return minutes * 60

    @property
    def publish_interval(self) -> float:
        """Return how often a frame is handed to the entities (0 = live)."""
        return self._publish_interval

    @property
    def persistent(self) -> bool:
        """Return True for the permanent connection mode."""
        return self._persistent

    @property
    def transport(self) -> JkBmsTransport:
        """Return the BLE transport (used by diagnostics)."""
        return self._transport

    @property
    def password(self) -> str | None:
        """Return the configured settings password."""
        return self._password

    # --------------------------------------------------------------- start ---
    async def async_start(self) -> None:
        """Start the background link and wait briefly for the first data."""
        self._stop.clear()
        await self._async_load_energy()
        self._link_task = self.config_entry.async_create_background_task(
            self.hass, self._async_link_loop(), f"{DOMAIN} link"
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
        if self._offline_timer is not None:
            self._offline_timer.cancel()
            self._offline_timer = None
        if self._publish_timer is not None:
            self._publish_timer.cancel()
            self._publish_timer = None
        self._pending_data = None
        self._energy_last_at = None
        self._available = False
        self._unregister_scan()
        await self._transport.async_disconnect()
        await self._async_save_energy()

    # -------------------------------------------------------------- frames ---
    @callback
    def _handle_cell_data(self, data: CellData) -> None:
        self._note_frame()
        self.frame_count += 1
        self._account_energy(data)
        self._pending_data = data
        now = self.hass.loop.time()
        if (
            self._publish_interval <= 0
            or now - self._last_publish >= self._publish_interval
        ):
            self._async_publish()
            return
        # The frame is kept, only the hand-over to the entities waits: the
        # recorder does not need one entry per second.
        if self._publish_timer is None:
            delay = self._publish_interval - (now - self._last_publish)
            self._publish_timer = self.hass.loop.call_later(delay, self._async_publish)

    @callback
    def _account_energy(self, data: CellData) -> None:
        """Integrate the power of the frame into the kWh counters."""
        now = self.hass.loop.time()
        last = self._energy_last_at
        self._energy_last_at = now
        if last is None:
            return
        elapsed = now - last
        if elapsed <= 0 or elapsed > ENERGY_MAX_GAP:
            return
        # 1 W for 1 h is 0.001 kWh: W * s / 3.6e6 = kWh.
        if data.power > 0:
            self.energy_charged += data.power * elapsed / 3_600_000.0
        elif data.power < 0:
            self.energy_discharged += -data.power * elapsed / 3_600_000.0
        self._energy_store.async_delay_save(self._energy_payload, ENERGY_SAVE_DELAY)

    def _energy_payload(self) -> dict[str, float]:
        """Return the counters as stored on disk."""
        return {
            "charged": round(self.energy_charged, 6),
            "discharged": round(self.energy_discharged, 6),
        }

    async def _async_load_energy(self) -> None:
        """Restore the energy counters of an earlier run."""
        try:
            stored = await self._energy_store.async_load()
        except (OSError, ValueError, TypeError, KeyError, HomeAssistantError) as err:
            _LOGGER.debug("%s: energy counters not loaded: %s", self.address, err)
            return
        if not isinstance(stored, dict):
            return
        try:
            self.energy_charged = float(stored.get("charged", 0.0))
            self.energy_discharged = float(stored.get("discharged", 0.0))
        except (TypeError, ValueError):
            return

    async def _async_save_energy(self) -> None:
        """Write the counters now (shutdown, reload)."""
        try:
            await self._energy_store.async_save(self._energy_payload())
        except (OSError, HomeAssistantError) as err:
            _LOGGER.debug("%s: energy counters not saved: %s", self.address, err)

    @callback
    def _async_publish(self) -> None:
        """Hand the last frame over to the entities."""
        if self._publish_timer is not None:
            self._publish_timer.cancel()
            self._publish_timer = None
        data = self._pending_data
        if data is None:
            return
        self._pending_data = None
        self._last_publish = self.hass.loop.time()
        self.async_set_updated_data(data)

    @callback
    def _note_frame(self) -> None:
        """Mark the BMS as fresh and restart the offline timer."""
        now = self.hass.loop.time()
        self._last_frame_at = now
        self.last_data_at = time.time()
        self.last_error = None
        if self._offline_timer is not None:
            self._offline_timer.cancel()
        if self._mark_offline:
            self._offline_timer = self.hass.loop.call_later(
                self._offline_after, self._async_mark_offline
            )
        if not self._available:
            self._available = True
            self.async_update_listeners()

    @callback
    def _async_mark_offline(self, reason: str | None = None) -> None:
        """Mark the BMS as unavailable after the grace period."""
        self._offline_timer = None
        self.last_error = reason or "no data"
        if not self._available:
            return
        self._available = False
        _LOGGER.debug(
            "%s: no data for %.0fs, marked as unavailable",
            self.address,
            self._offline_after,
        )
        self.async_update_listeners()

    @callback
    def _handle_settings(self, settings: Settings) -> None:
        self._note_frame()
        self.settings = settings
        for listener in list(self._switch_listeners):
            listener()

    @callback
    def _handle_device_info(self, info: DeviceInfo) -> None:
        self._note_frame()
        if self.device_info == info:
            return
        self.device_info = info
        for listener in list(self._info_listeners):
            listener()

    @callback
    def async_add_switch_listener(
        self, listener: Callable[[], None]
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
        self, listener: Callable[[], None]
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
        """Keep the connection open and reconnect when it really drops.

        The BMS beeps on every new connection. A link that delivers data is
        held open and re-established when it drops (that beeps once, the BMS
        was awake anyway). A link that connects but stays silent is a dead
        end: the BMS beeped for nothing, so it is not retried until the
        integration is reloaded. A refused connection is retried at most
        ``MAX_CONNECT_ATTEMPTS`` times.
        """
        delay = RETRY_DELAY
        while not self._stop.is_set():
            if self._connect_failures >= MAX_CONNECT_ATTEMPTS:
                reason = (
                    f"gave up after {self._connect_failures} attempts, reload to retry"
                )
                self.last_error = reason
                _LOGGER.warning(
                    "%s: %d connection attempts failed, staying quiet until reload",
                    self.address,
                    self._connect_failures,
                )
                self._async_mark_offline(reason)
                return
            ble_device: BLEDevice | None = self._async_ble_device()
            if ble_device is None:
                self.last_error = "device not found"
                self._connect_failures += 1
                _LOGGER.debug(
                    "%s: not in reach (attempt %d of %d)",
                    self.address,
                    self._connect_failures,
                    MAX_CONNECT_ATTEMPTS,
                )
                await self._async_sleep(delay)
                delay = min(delay * 2, MAX_RETRY_DELAY)
                continue
            try:
                await self._transport.async_connect(ble_device, self.device_name)
            except Exception as err:  # any error ends the attempt
                self.last_error = f"{type(err).__name__}: {err}"
                self._connect_failures += 1
                _LOGGER.debug(
                    "%s: connect attempt %d of %d failed: %r",
                    self.address,
                    self._connect_failures,
                    MAX_CONNECT_ATTEMPTS,
                    err,
                )
                await self._async_sleep(delay)
                delay = min(delay * 2, MAX_RETRY_DELAY)
                continue
            delay = RETRY_DELAY
            _LOGGER.debug("%s: connected", self.address)
            try:
                await self._async_serve_connection()
            finally:
                await self._transport.async_disconnect()
            self._transport.last_link_had_data = self._transport.frames > 0
            self.connect_count += 1
            if not self._transport.last_link_had_data:
                # The BMS accepted the link but never sent a frame: the
                # protocol answer is missing, a new connection makes it beep
                # again without any gain. Stay quiet until a reload.
                reason = "connected but no data, reload to retry"
                self.last_error = reason
                _LOGGER.warning(
                    "%s: connected but no data, staying quiet until reload",
                    self.address,
                )
                self._async_mark_offline(reason)
                return
            self._connect_failures = 0
            self.last_error = "connection lost"
            # The link worked and dropped: reconnect after a short pause.
            await self._async_sleep(delay)

    @callback
    def _async_ble_device(self) -> BLEDevice | None:
        """Return the BMS via the configured adapter, or via any scanner."""
        return async_ble_device(self.hass, self.address, self.adapter)

    async def _async_sleep(self, delay: float) -> None:
        """Sleep, but wake up early on shutdown."""
        try:
            await asyncio.wait_for(self._stop.wait(), delay)
        except TimeoutError:
            pass

    async def _async_serve_connection(self) -> None:
        """Keep the stream alive while the link stays up.

        Returns only when the transport is disconnected or the stop event is
        set; a silent link is revived with a plain request (no reconnect).
        """
        timeout = (
            STALE_TIMEOUT_PERSISTENT if self._persistent else STALE_TIMEOUT_INTERVAL
        )
        self._last_frame_at = self.hass.loop.time()
        while not self._stop.is_set() and self._transport.connected:
            await asyncio.sleep(1)
            if not self._transport.connected:
                return
            idle = self.hass.loop.time() - self._last_frame_at
            if idle > timeout:
                # The BMS is silent although the link is up: drop the stale
                # link instead of waiting forever.
                _LOGGER.debug("%s: no data for %.0fs, reconnecting", self.address, idle)
                await self._transport.async_disconnect()
                return
            if idle > timeout / 3:
                # A request that is acknowledged restarts the stream.
                await self._async_send(CMD_CELL_INFO)
            if self.settings is None and idle > timeout / 3:
                # 0x96 answers with the settings frame and the cell data,
                # 0x97 only with the device info: settings never arrive there.
                await self._async_send(CMD_CELL_INFO)

    async def _async_send(self, register: int, value: int = 0, length: int = 0) -> None:
        """Send one command frame, ignoring link errors."""
        try:
            await self._transport.async_send(register, value, length)
        except BleakError as err:
            _LOGGER.debug("%s: write failed: %s", self.address, err)
        else:
            self._last_query_at = self.hass.loop.time()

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
        """Write a switch register and wait until the BMS reports it back.

        The current state is never trusted: the switch may hold a state from
        an old settings frame (HA learns the last state the user toggled) and
        giving up on that would skip a write the BMS needs. The write is
        confirmed by the settings frame the BMS sends back; a settings frame
        that stays at the old state is answered with a fresh read request once
        before the write is reported as failed.
        """
        if register not in _WRITE_REGISTERS:
            raise HomeAssistantError(f"Unknown register 0x{register:02X}")
        if not self._transport.connected:
            raise HomeAssistantError(
                f"{self.device_name or self.address}: not connected"
            )
        await self._check_password()
        for attempt in range(WRITE_ATTEMPTS):
            await self._async_hold_write(register, enabled=enabled)
            if await self._async_await_switch(register, enabled=enabled):
                return
            if attempt + 1 < WRITE_ATTEMPTS:
                _LOGGER.debug(
                    "%s: register 0x%02X was not confirmed, writing again",
                    self.address,
                    register,
                )
        raise HomeAssistantError(
            f"The BMS did not confirm the change (register 0x{register:02X})"
        )

    async def _async_hold_write(self, register: int, *, enabled: bool) -> None:
        """Send one switch command the way the BMS accepts it."""
        # A write that arrives while the BMS still answers a query is
        # acknowledged but dropped: keep the pause since the last query.
        last = self._last_query_at
        if last is not None:
            wait = WRITE_SETTLE - (self.hass.loop.time() - last)
            if wait > 0:
                await asyncio.sleep(wait)
        await self._transport.async_send(register, 1 if enabled else 0, 4)
        # Give the BMS time to apply the value before the read request.
        await asyncio.sleep(WRITE_READBACK_DELAY)
        # Ask for the settings frame (0x96 answers with both frames); the BMS
        # reports the new state in the frame it sends back.
        await self._async_send(CMD_CELL_INFO)

    async def _async_await_switch(self, register: int, *, enabled: bool) -> bool:
        """Return True once the BMS reports the requested state."""
        deadline = self.hass.loop.time() + WRITE_CONFIRM_TIMEOUT
        while self.hass.loop.time() < deadline:
            if not self._transport.connected:
                raise HomeAssistantError("Connection lost while writing")
            if self.switch_state(register) is enabled:
                return True
            await asyncio.sleep(0.2)
        return False

    async def _check_password(self) -> None:
        """Refuse a write when the configured password does not match the BMS.

        The BMS has no password check of its own; the password is stored in the
        device info frame and only protects against accidental changes.
        """
        info = self.device_info
        if info is None:
            return
        stored = info.settings_password
        if stored and self._password and stored != self._password:
            raise HomeAssistantError(
                "The settings password does not match the password stored in the BMS"
            )

    async def async_refresh_details(self) -> None:
        """Request device info and settings, used by diagnostics."""
        if not self._transport.connected:
            return
        await self._async_send(CMD_DEVICE_INFO)
        await self._async_send(CMD_CELL_INFO)
