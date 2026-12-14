"""Config flow for the JK-BMS BLE integration."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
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
    async_scanner_devices_by_address,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, format_mac
from homeassistant.helpers.device_registry import (
    async_entries_for_config_entry as devices_of_entry,
)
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

from .bt import async_ble_device
from .const import (
    CONF_ADAPTER,
    CONF_PASSWORD,
    DOMAIN,
    HANDSHAKE_TIMEOUT,
    MANUFACTURER,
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
DOMAIN_BLUETOOTH = "bluetooth"


class NothingDiscoveredError(Exception):
    """No bluetooth device could be selected."""


class InvalidAdapterError(ValueError):
    """The submitted adapter is not one of the offered options."""


def looks_like_jk_bms(name: str | None) -> bool:
    """Return True if an advertised name belongs to a JK BMS."""
    return bool(name) and name.upper().startswith(MANUFACTURER_KEYS)


def _device_has_connection(hass: Any, address: str) -> bool:
    """Return True if an integration registered a device for a bluetooth address.

    The device registry keeps one entry per connection, so a configuration
    entry that has no device for the address means it is unknown.
    """
    registry = async_get_device_registry(hass)
    connection = (CONNECTION_BLUETOOTH, format_mac(address))
    for entry in hass.config_entries.async_entries():
        for device in devices_of_entry(registry, entry.entry_id):
            if connection in device.connections:
                return True
    return False


def _is_bluetooth_device(
    hass: Any,
    info: BluetoothServiceInfoBleak,
    local_sources: set[str],
) -> bool:
    """Return True for a device in use by the bluetooth integration.

    That are devices visible through the adapters of this host and devices that
    already have a bluetooth config entry. Everything else in the air is not
    offered.
    """
    address = format_mac(info.address)
    if info.source in local_sources:
        return True
    return _device_has_connection(hass, address)


class JkBmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle discovery and the manual setup."""

    VERSION = 1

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
        """Collect every discovered device (not only the connectable ones).

        The BMS stops advertising while another client is connected, so it may
        be listed as non-connectable right now; the flow then asks for a fresh
        advertisement before it connects.
        """
        configured = {
            str(entry.unique_id).lower() for entry in self._async_current_entries()
        }
        connectable: dict[str, BluetoothServiceInfoBleak] = {
            format_mac(info.address): info
            for info in async_discovered_service_info(self.hass, connectable=True)
        }
        devices: dict[str, BluetoothServiceInfoBleak] = dict(connectable)
        for info in async_discovered_service_info(self.hass, connectable=False):
            devices.setdefault(format_mac(info.address), info)
        local_sources = self._local_adapter_sources()
        _LOGGER.debug(
            "Adapter sources: %s, device sources: %s, devices: %s",
            sorted(local_sources),
            sorted({info.source for info in devices.values()}),
            sorted(
                (address, info.source, info.name) for address, info in devices.items()
            ),
        )
        # Devices that are set up via bluetooth, discovered by it, or visible
        # through the adapters of this host. BMS units of other integrations
        # (Batmon and similar) are offered as well.
        selectable = self._bms_addresses(configured) | {
            address
            for address, info in devices.items()
            if looks_like_jk_bms(info.name)
            or JK_SERVICE_UUID in (info.service_uuids or ())
            or _is_bluetooth_device(self.hass, info, local_sources)
        }
        self._discovered = {
            address: info
            for address, info in devices.items()
            if (address in connectable or address in selectable)
            and address not in configured
        }
        return bool(self._discovered)

    def _bms_addresses(self, configured: set[str]) -> set[str]:
        """Return the addresses of JK BMS devices of other integrations."""
        found: set[str] = set()
        registry = async_get_device_registry(self.hass)
        devices = (
            device
            for entry in self._async_current_entries()
            for device in devices_of_entry(registry, entry.entry_id)
        )
        for device in devices:
            if MANUFACTURER.lower() not in (device.manufacturer or "").lower() and (
                not looks_like_jk_bms(device.model)
            ):
                continue
            for domain, value in device.connections:
                if domain == CONNECTION_BLUETOOTH:
                    address = format_mac(value)
                    if address not in configured:
                        found.add(address)
        return found

    def _local_adapter_sources(self) -> set[str]:
        """Return the scanner sources of the bluetooth adapters of this host.

        Only the devices of the bluetooth config entries are inspected, so a
        proxy is never mistaken for an adapter.
        """
        sources: set[str] = set()
        registry = async_get_device_registry(self.hass)
        for entry in self._async_current_entries():
            if entry.domain != DOMAIN_BLUETOOTH:
                continue
            address = str(entry.data.get(CONF_ADDRESS, ""))
            if not address:
                continue
            # Adapters carry the MAC of the radio, proxies only the ESPHost MAC.
            devices = registry.devices.get_devices_for_config_entry_id(entry.entry_id)
            radios = [
                connection[1]
                for device in devices
                for connection in device.connections
                if connection[0] == CONNECTION_BLUETOOTH
            ]
            if not radios:
                continue
            sources.add(f"hci{entry.data.get('hci', 0)}")
            sources.update(f"{radio}_adapter" for radio in radios)
        return sorted(sources)

    def _async_adapter_options(self, address: str | None) -> list[tuple[str, str]]:
        """Return the adapters and proxies, the device's own source first."""
        options: dict[str, str] = {}
        local = self._local_adapter_sources()
        for source in self._async_device_sources(address):
            options[source] = _adapter_label(self.hass, source, local)
        for source in self._async_all_sources():
            options.setdefault(source, _adapter_label(self.hass, source, local))
        if self._adapter:
            options.setdefault(
                self._adapter, _adapter_label(self.hass, self._adapter, local)
            )
        return sorted(
            options.items(),
            key=lambda item: (
                item[0] != self._adapter,
                not _is_local(item[0]),
                item[0],
            ),
        )

    def _async_device_sources(self, address: str | None) -> list[str]:
        """Return the scanners (adapter or proxy) that reported the device."""
        if not address:
            return []
        sources: list[str] = []
        for found in _async_scanner_devices(self.hass, address):
            source = str(found.scanner.source)
            if source not in sources:
                sources.append(source)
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
        ble_device = _async_ble_device(self.hass, self._address, None)
        _LOGGER.debug(
            "Setup of %s via %s: BluetoothScannerDevice %s",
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
            self._probe_error = "cannot_connect"
        finally:
            await transport.async_disconnect()
        if transport.password_matches is False:
            self._password_wrong = True
        return transport.device_info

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


def _is_local(source: str) -> bool:
    """Return True for a local adapter source.

    Home Assistant binds the adapter to its MAC (``a8:a0:92:de:cd:66_adapter``),
    older releases and some proxies use ``hci0`` / ``hci0_adapter``.
    """
    if _HCI.fullmatch(source):
        return True
    return source.endswith(ADAPTER_SOURCE_SUFFIX)


def _adapter_label(
    hass: Any,
    source: str,
    local: set[str] | None = None,
) -> str:
    """Label a scanner source as local adapter or proxy."""
    if _is_local(source) or (local and source in local):
        return "Bluetooth"
    return f"Bluetooth-Proxy ({source})"


def _async_scanner_devices(hass: Any, address: str | None) -> Iterable[Any]:
    """Return the scanner results of an address."""
    if not address:
        return ()
    return async_scanner_devices_by_address(hass, address, connectable=True)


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


def _async_ble_device(hass: Any, address: str, adapter: str | None) -> Any:
    """Return the BLEDevice of the address, preferably via the chosen adapter."""
    return async_ble_device(hass, address, adapter)
