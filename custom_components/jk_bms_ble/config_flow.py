"""Config flow for the JK-BMS BLE integration."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

try:  # Home Assistant 2026.x
    import probatio
except ModuleNotFoundError:  # older releases use voluptuous
    import voluptuous as probatio  # type: ignore[no-redef]
from bleak.exc import BleakError
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_current_scanners,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, format_mac
from homeassistant.helpers.device_registry import (
    async_get as async_get_device_registry,
)
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .bt import (
    adapter_label,
    async_ble_device,
    async_scanner_sources,
    async_wait_for_addresses,
    is_local_source,
)
from .const import (
    CONF_ADAPTER,
    CONF_PASSWORD,
    DOMAIN,
    HANDSHAKE_TIMEOUT,
    JK_MANUFACTURER_ID,
    JK_SERIAL_NAME,
    MANUFACTURER_KEYS,
    PASSWORD_CHECK_TIMEOUT,
)
from .options_flow import JkBmsOptionsFlow
from .protocol import DeviceInfo
from .transport import ProbeTransport

_LOGGER = logging.getLogger(__name__)

ADAPTER_SOURCE_SUFFIX = "_adapter"
# Service of the notification characteristic of a JK BMS.
JK_SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
_HCI = re.compile(r"hci\d+")
_MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}", re.IGNORECASE)
_MAC_IN_TEXT = re.compile(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}")
DOMAIN_BLUETOOTH = "bluetooth"
# Sleepy BMS units need an active scan to show up again.
_WAIT_FOR_ADVERTISEMENT = 25.0


class NothingDiscoveredError(Exception):
    """No bluetooth device could be selected."""


class InvalidAdapterError(ValueError):
    """The submitted adapter is not one of the offered options."""


def looks_like_jk_bms(
    name: str | None,
    service_uuids: Iterable[str] = (),
    manufacturer_data: Mapping[int, bytes] | None = None,
) -> bool:
    """Return True if an advertisement belongs to a JK BMS.

    Older firmware advertises ``JK_B2A8S20P``, newer ones only the serial
    number (``411122C1369``). Both are recognised by the JK service, the
    manufacturer id or the name prefix.
    """
    if not name and not service_uuids and not manufacturer_data:
        return False
    if name and name.upper().startswith(MANUFACTURER_KEYS):
        return True
    if service_uuids and JK_SERVICE_UUID in service_uuids:
        return True
    if manufacturer_data and JK_MANUFACTURER_ID in manufacturer_data:
        return True
    return bool(name) and bool(JK_SERIAL_NAME.match(name.strip()))


class JkBmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle discovery and the manual setup."""

    VERSION = 2

    def __init__(self) -> None:
        """Initialize the flow."""
        self._address: str | None = None
        self._adapter: str | None = None
        self._password: str = ""
        self._advertised_name: str | None = None
        self._device_info: DeviceInfo | None = None
        self._probe_error: str | None = None
        self._password_wrong = False
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        self._attempts = 0
        self._free_address = False

    # -------------------------------------------------------------- discovery ---
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a device found by the bluetooth integration."""
        address = format_mac(discovery_info.address)
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured(updates={CONF_ADDRESS: address})
        self._address = address
        self._adapter = discovery_info.source
        self._advertised_name = discovery_info.name
        self.context["title_placeholders"] = {
            "name": discovery_info.name or address,
            "address": address,
        }
        self._device_info = await self._async_probe()
        return await self.async_step_bluetooth_confirm()

    @callback
    def async_on_form_change(self, field: str, value: Any) -> None:
        """Store stream updates of the dialog (new HA frontend)."""
        if field != CONF_PASSWORD:
            return
        password = str(value or "").strip()
        if password != self._password:
            self._password = password
            self._device_info = None

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the discovered device, the adapter and the password."""
        assert self._address is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            password = str(user_input.get(CONF_PASSWORD) or "").strip()
            adapter = str(user_input.get(CONF_ADAPTER) or self._adapter or "")
            if password and not password.isdigit():
                errors["base"] = "invalid_password"
            else:
                if password != self._password or adapter != self._adapter:
                    self._password = password
                    self._adapter = adapter or None
                    self._device_info = None
                if self._device_info is None:
                    self._device_info = await self._async_probe()
                if self._device_info is None:
                    errors["base"] = self._probe_error or "cannot_connect"
                else:
                    return self._async_create_entry()
        if self._password_wrong:
            errors = errors or {}
            errors["base"] = "invalid_password"
            self._password_wrong = False
        return self._async_show_form(
            "bluetooth_confirm",
            errors or ({"base": self._probe_error} if self._probe_error else {}),
            self._placeholders(),
        )

    # ----------------------------------------------------------------- manual ---
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the device and the adapter that is used for the connection."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._attempts += 1
            address = format_mac(str(user_input.get(CONF_ADDRESS) or "").strip())
            password = str(user_input.get(CONF_PASSWORD) or "").strip()
            adapter = str(user_input.get(CONF_ADAPTER) or "")
            if (
                adapter
                and self._adapter_options
                and not _is_option(adapter, self._adapter_options)
            ):
                _LOGGER.debug(
                    "Adapter %s is not offered (%s), ignoring it",
                    adapter,
                    self._adapter_options,
                )
                adapter = ""
            await self.async_set_unique_id(address)
            self._abort_if_unique_id_configured()
            self._address = address
            if adapter:
                self._adapter = adapter
            if password and not password.isdigit():
                errors["base"] = "invalid_password"
            else:
                self._password = password
                self._device_info = await self._async_probe()
                if self._device_info is not None:
                    return self._async_create_entry()
                errors["base"] = self._probe_error or "cannot_connect"
                # The address from the device list could not be used; let the
                # user type it, the list may hold a malformed entry.
                self._free_address = True
        self._async_collect_devices()
        if self._password_wrong:
            errors = errors or {}
            errors["base"] = "invalid_password"
            self._password_wrong = False
        return self._async_show_form("user", errors)

    @callback
    def _async_show_form(
        self,
        step_id: str,
        errors: dict[str, str],
        placeholders: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        """Show the dialog with the current values and stream updates."""
        try:
            schema = self._build_schema(self._address, self._password)
        except NothingDiscoveredError:
            # keep the dialog: the step then offers a free text field
            schema = probatio.Schema(
                {
                    probatio.Required(CONF_ADDRESS): TextSelector(),
                    probatio.Optional(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            )
            _LOGGER.debug("No bluetooth device found, manual address needed")
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    # ------------------------------------------------------------------- form ---
    @callback
    def async_set_device(self, address: str) -> None:
        """Remember the device the user selected in the form."""
        address = format_mac(address.strip())
        if address == self._address:
            return
        self._address = address
        self._device_info = None
        self._probe_error = None
        info = self._discovered.get(address)
        if info is not None:
            self._adapter = info.source

    @callback
    def async_set_password(self, password: str) -> None:
        """Remember the password the user entered in the form."""
        self._password = password.strip()

    def _build_schema(self, selected: str | None, password: str) -> probatio.Schema:
        """Build the form fields with device, adapter and password."""
        self._async_collect_devices()
        devices = sorted(
            self._discovered.values(),
            key=lambda info: (
                not looks_like_jk_bms(info.name),
                (info.name or "").lower(),
            ),
        )
        schema: dict[Any, Any] = {}
        if not devices and not selected:
            raise NothingDiscoveredError
        if self._free_address or self._attempts >= 3:
            schema[probatio.Required(CONF_ADDRESS, default=selected or "")] = (
                TextSelector()
            )
        elif not devices:
            schema[probatio.Required(CONF_ADDRESS)] = TextSelector()
        else:
            schema[probatio.Required(CONF_ADDRESS)] = _select(
                _device_options(devices),
                selected,
            )
        self._adapter_options = self._async_adapter_options(selected)
        if self._adapter_options:
            schema[probatio.Optional(CONF_ADAPTER)] = _select(
                self._adapter_options, self._adapter
            )
        if password:
            schema[probatio.Optional(CONF_PASSWORD, default=password)] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
        else:
            schema[probatio.Optional(CONF_PASSWORD)] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
        return probatio.Schema(schema)

    def _async_collect_devices(self) -> bool:
        """Collect the BMS units that are in reach (connectable or not).

        The BMS stops advertising while another client is connected, so it may
        be listed as non-connectable right now. Other devices of the radio are
        not offered; a BMS that is unknown is typed in by hand.
        """
        configured = {
            str(entry.unique_id).lower() for entry in self._async_current_entries()
        }
        devices: dict[str, BluetoothServiceInfoBleak] = {}
        for connectable in (True, False):
            for info in async_discovered_service_info(
                self.hass, connectable=connectable
            ):
                address = format_mac(info.address)
                if address in configured:
                    continue
                if looks_like_jk_bms(
                    info.name, info.service_uuids or (), info.manufacturer_data
                ):
                    devices.setdefault(address, info)
                elif address in devices:
                    continue
        self._discovered = devices
        _LOGGER.debug(
            "Offered BMS units: %s",
            sorted((address, info.name) for address, info in devices.items()),
        )
        return bool(self._discovered)

    def _local_adapter_sources(self) -> set[str]:
        """Return the scanner sources of the bluetooth adapters of this host.

        Both the adapter names (``hci0``) and the MACs of the radios are
        collected: Home Assistant 2026.12 reports advertisements with the MAC
        of the adapter as source. Only the devices of the bluetooth config
        entries are inspected, so a proxy is never mistaken for an adapter.
        """
        sources: set[str] = set()
        registry = async_get_device_registry(self.hass)
        for entry in self._async_current_entries():
            if entry.domain != DOMAIN_BLUETOOTH:
                continue
            sources.update(_adapter_entry_sources(registry, entry))
        return sorted(sources)

    def _async_adapter_options(self, address: str | None) -> list[tuple[str, str]]:
        """Return the adapters and proxies, the device's own source first."""
        options: dict[str, str] = {}
        local = self._local_adapter_sources()
        for source in self._async_device_sources(address):
            options[source] = adapter_label(source, local)
        for source in self._async_all_sources():
            options.setdefault(source, adapter_label(source, local))
        if self._adapter:
            options.setdefault(self._adapter, adapter_label(self._adapter, local))
        return sorted(
            options.items(),
            key=lambda item: (
                item[0] != self._adapter,
                not is_local_source(item[0], local),
                item[0],
            ),
        )

    def _async_device_sources(self, address: str | None) -> list[str]:
        """Return the scanners (adapter or proxy) that reported the device."""
        if not address:
            return []
        sources = async_scanner_sources(self.hass, address)
        info = self._discovered.get(address)
        if info is not None and info.source not in sources:
            sources.append(info.source)
        return sources

    def _async_all_sources(self) -> list[str]:
        """Return every bluetooth adapter and proxy of this installation."""
        sources = [adapter.source for adapter in async_current_scanners(self.hass)]
        for entry in self._async_current_entries():
            if entry.domain == "bluetooth" and entry.unique_id:
                source = str(entry.unique_id)
                if source not in sources:
                    sources.append(source)
        return sources

    def _async_create_entry(self) -> ConfigFlowResult:
        """Create the entry with address and adapter, password as option."""
        assert self._address is not None
        data = {CONF_ADDRESS: self._address}
        if self._adapter:
            data[CONF_ADAPTER] = self._adapter
        return self.async_create_entry(
            title=self._title(),
            data=data,
            options={CONF_PASSWORD: self._password} if self._password else {},
        )

    def _title(self) -> str:
        info = self._device_info
        if info is not None and info.name:
            return info.name
        if info is not None and info.model:
            return info.model
        return self._advertised_name or self._address or "JK BMS"

    def _placeholders(self) -> dict[str, str]:
        info = self._device_info
        return {
            "name": self._title(),
            "address": self._address or "",
            "model": info.model if info else "",
            "hw_version": info.hardware_version if info else "",
            "sw_version": info.software_version if info else "",
            "serial_number": info.serial_number if info else "",
        }

    async def _async_probe(self) -> DeviceInfo | None:
        """Connect briefly and read the identification frame."""
        self._probe_error = None
        if self._address is None:
            self._probe_error = "cannot_connect"
            return None
        # Any advertising path is good enough: blocking a setup only because the
        # chosen adapter has no fresh advertisement helps nobody.
        ble_device = self._async_ble_device()
        if ble_device is None:
            # Sleepy devices advertise rarely and a passive scanner may have
            # missed the last packet: hold an active scan for a moment.
            _LOGGER.debug(
                "%s is not advertised right now, waiting for %s",
                self._address,
                _WAIT_FOR_ADVERTISEMENT,
            )
            await async_wait_for_addresses(
                self.hass, [self._address], _WAIT_FOR_ADVERTISEMENT
            )
            ble_device = self._async_ble_device()
        _LOGGER.debug(
            "Setup of %s via %s: BLEDevice %s",
            self._address,
            self._adapter,
            ble_device,
        )
        if ble_device is None:
            _LOGGER.debug(
                "%s is not advertised by any scanner right now",
                self._address,
            )
            self._probe_error = "device_not_visible"
            return None
        transport = ProbeTransport(self._password or None)
        timeout = HANDSHAKE_TIMEOUT + (
            PASSWORD_CHECK_TIMEOUT if transport.password else 0
        )
        try:
            await asyncio.wait_for(
                transport.async_probe(self.hass, ble_device, self._advertised_name),
                timeout,
            )
        except TimeoutError:
            self._probe_error = "timeout"
        except BleakError as err:
            _LOGGER.debug("Probe of %s failed: %s", self._address, err)
            # The BMS answers a second central with a disconnect; that happens
            # while the JK app or another integration holds the link.
            self._probe_error = (
                "in_use"
                if "disconnect" in str(err).lower()
                or "not connected" in str(err).lower()
                else "cannot_connect"
            )
        finally:
            await transport.async_disconnect()
        if transport.password_matches is False:
            self._password_wrong = True
        return transport.device_info

    def _async_ble_device(self) -> Any:
        """Return the BMS via the chosen adapter, or via any scanner."""
        return async_ble_device(self.hass, self._address or "", self._adapter)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> JkBmsOptionsFlow:
        """Return the options flow."""
        return JkBmsOptionsFlow(config_entry)


def _is_marker(key: Any) -> bool:
    """Return True for a schema marker (Required/Optional)."""
    marker = getattr(probatio, "Marker", None)
    return marker is not None and isinstance(key, marker)


def _is_required(key: Any) -> bool:
    """Return True for a required schema key."""
    marker = getattr(probatio, "Marker", None)
    if marker is not None:
        return isinstance(key, marker) and type(key).__name__ == "Required"
    # voluptuous: only Optional carries a default
    return getattr(key, "default", None) is probatio.UNDEFINED


def _is_option(value: str, options: list[tuple[str, str]]) -> bool:
    """Return True if the value is one of the select options."""
    return any(value == option for option, _label in options)


def _select(pairs: list[tuple[str, str]], selected: str | None) -> SelectSelector:
    """Return a dropdown selector, the frontend preselects the first option."""
    ordered = list(pairs)
    if selected:
        for index, (value, _label) in enumerate(ordered):
            if value == selected:
                ordered.insert(0, ordered.pop(index))
                break
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=value, label=label) for value, label in ordered
            ],
            mode=SelectSelectorMode.DROPDOWN,
            sort=False,
        )
    )


def _adapter_entry_sources(registry: Any, entry: Any) -> set[str]:
    """Return the scanner sources of one bluetooth config entry."""
    sources: set[str] = set()
    # 2026.12 stores nothing in entry.data any more; the name of the device
    # ("hci0 (A8:A0:92:DE:CD:66)") and its bluetooth connection carry the
    # adapter name and the MAC of the radio.
    if match := re.search(r"hci\d+", str(entry.title or "")):
        sources.add(match.group())
    if entry.unique_id:
        sources.add(str(entry.unique_id))
    # Supported lookup instead of the deprecated registry mapping: an adapter
    # entry is found by the bluetooth connection of its radio.
    device = None
    if entry.unique_id:
        finder = getattr(registry, "async_get_device_by_connection", None)
        if callable(finder):
            device = finder(entry.entry_id, (CONNECTION_BLUETOOTH, entry.unique_id))
        else:
            device = registry.async_get_device(
                connections={(CONNECTION_BLUETOOTH, str(entry.unique_id))}
            )
    if device is None:
        return sources
    for connection in device.connections:
        if connection[0] == CONNECTION_BLUETOOTH:
            sources.add(connection[1])
            sources.add(f"{connection[1]}_adapter")
    # Proxies have no bluetooth connection, but MAC in the name.
    if device.name and (label_mac := _MAC_IN_TEXT.search(device.name)):
        sources.add(label_mac.group())
        if hci := re.search(r"hci\d+", device.name):
            sources.add(hci.group())
    return sources


def _device_options(devices: list[BluetoothServiceInfoBleak]) -> list[tuple[str, str]]:
    """Return address/label pairs; labels stay short for the new frontend."""
    options: list[tuple[str, str]] = []
    for info in devices:
        address = format_mac(info.address)
        name = (info.name or "").strip()
        if not name or _is_mac(name.replace("-", ":")):
            name = address
        elif name != address:
            name = f"{name} ({address})"
        options.append((address, name))
    return options


def _is_mac(value: str | None) -> bool:
    """Return True for a (upper case) bluetooth address with colons."""
    return bool(value) and bool(_MAC.fullmatch(value))
