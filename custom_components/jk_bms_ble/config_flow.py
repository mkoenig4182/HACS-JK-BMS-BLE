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
    CONF_ENTITY_GROUPS,
    CONF_ENTITY_MODE,
    CONF_NAME,
    CONF_PASSWORD,
    DEFAULT_ENTITY_MODE,
    DOMAIN,
    HANDSHAKE_TIMEOUT,
    JK_MANUFACTURER_ID,
    JK_SERIAL_NAME,
    MANUFACTURER_KEYS,
    PASSWORD_CHECK_TIMEOUT,
)
from .options_flow import JkBmsOptionsFlow
from .protocol import DeviceInfo
from .tiers import (
    MODE_DEFAULT,
    MODE_EXPERT,
    SECTION_POWER,
    SECTION_STATUS,
    groups_for_section,
)
from .transport import ProbeTransport
from .view_flow import (
    group_selector,
    selected_groups,
    submitted_mode,
    view_selector,
)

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

    # Must match MIGRATION_VERSION, otherwise Home Assistant skips migrations.
    VERSION = 6

    def __init__(self) -> None:
        """Initialize the flow."""
        self._address: str | None = None
        self._adapter: str | None = None
        self._password: str = ""
        self._name: str = ""
        self._entity_mode: str = DEFAULT_ENTITY_MODE
        self._entity_groups: list[str] = []
        self._advertised_name: str | None = None
        self._device_info: DeviceInfo | None = None
        self._probe_error: str | None = None
        self._password_wrong = False
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        self._attempts = 0
        self._free_address = False
        self._adapter_options: list[tuple[str, str]] = []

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
        # Kept so that the scanner of the advertisement can pre-select the
        # adapter if the connection through it fails.
        self._discovered[address] = discovery_info
        self.context["title_placeholders"] = {
            "name": discovery_info.name or address,
            "address": address,
        }
        self._device_info = await self._async_probe()
        return await self.async_step_bluetooth_confirm()

    @callback
    def async_on_form_change(self, field: str, value: Any) -> None:
        """Store stream updates of the dialog (new HA frontend)."""
        if field == CONF_ENTITY_MODE:
            # The group lists follow the mode, the dialog is shown again.
            if value in (MODE_DEFAULT, MODE_EXPERT) and value != self._entity_mode:
                self._entity_mode = str(value)
            return
        if field != CONF_PASSWORD:
            return
        password = str(value or "").strip()
        if password != self._password:
            self._password = password
            self._device_info = None

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the discovered device and its settings password.

        The BMS was found by a scanner of this installation, so that scanner
        is used for the connection and no adapter is offered: asking the user
        to pick the one that just reported the device only invites a wrong
        answer. If the connection fails, the adapter is offered (default: the
        scanner that reported the device).
        """
        assert self._address is not None
        if user_input is not None:
            adapter = str(user_input.get(CONF_ADAPTER) or "")
            # An adapter from the form of a failed attempt wins over the
            # scanner that reported the device.
            if adapter and adapter != self._adapter:
                self._adapter = adapter
                self._device_info = None
        else:
            self._adapter = self._discovered_source or self._adapter
            self._password = ""
            self._name = self._default_name()
            self._entity_mode = DEFAULT_ENTITY_MODE
            self._entity_groups = []
        return await self._async_confirm(
            "bluetooth_confirm", user_input, offer_adapter=False
        )

    async def _async_confirm(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        *,
        offer_adapter: bool,
    ) -> ConfigFlowResult:
        """Validate the password, connect and show the dialog again if it fails."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_read_view(user_input)
            password = str(user_input.get(CONF_PASSWORD) or "").strip()
            if password and not password.isdigit():
                errors["base"] = "invalid_password"
            else:
                self._name = str(user_input.get(CONF_NAME) or "").strip()
                if password != self._password:
                    self._password = password
                    self._device_info = None
                if self._device_info is None:
                    self._device_info = await self._async_probe()
                if self._device_info is None:
                    errors["base"] = self._probe_error or "cannot_connect"
                    # The scanner may be out of reach or busy: let the user
                    # choose another one.
                    offer_adapter = True
                else:
                    return self._async_create_entry()
        if self._password_wrong:
            errors["base"] = "invalid_password"
            self._password_wrong = False
        if not errors and self._probe_error:
            errors["base"] = self._probe_error
        return self._async_show_form(
            step_id,
            errors,
            self._placeholders(),
            show_adapter=offer_adapter,
        )

    def _preferred_adapter(self, address: str | None) -> str | None:
        """Return the scanner the form starts with.

        Discovery passes the scanner that reported the BMS. The manual dialog
        keeps the last choice, otherwise the first local adapter: a proxy is
        never preselected by guesswork.
        """
        if self._discovered_source:
            return self._discovered_source
        local = self._local_adapter_sources()
        options = self._async_adapter_options(address)
        if self._adapter and self._adapter in [value for value, _ in options]:
            return self._adapter
        for source in self._async_device_sources(address):
            if is_local_source(source, local):
                return source
        for source in self._async_all_sources():
            if is_local_source(source, local):
                return source
        return self._adapter

    def _default_name(self) -> str:
        """Return the name the dialog suggests: the serial number of the BMS."""
        info = self._device_info
        if info is not None and info.serial_number:
            return info.serial_number
        return self._advertised_name or ""

    @property
    def _discovered_source(self) -> str | None:
        """Return the scanner that reported the BMS via bluetooth discovery."""
        info = self._discovered.get(self._address or "")
        return info.source if info is not None else None

    # ----------------------------------------------------------------- manual ---
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the device and the adapter that is used for the connection."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._attempts += 1
            self._async_read_view(user_input)
            address = format_mac(str(user_input.get(CONF_ADDRESS) or "").strip())
            password = str(user_input.get(CONF_PASSWORD) or "").strip()
            self._name = str(user_input.get(CONF_NAME) or "").strip()
            adapter = str(user_input.get(CONF_ADAPTER) or "")
            if not adapter:
                # A client may leave the untouched field out: use its default.
                adapter = self._adapter_options[0][0] if self._adapter_options else ""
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
        *,
        show_adapter: bool = True,
    ) -> ConfigFlowResult:
        """Show the dialog with the current values and stream updates."""
        try:
            schema = self._build_schema(
                self._address,
                self._password,
                show_address=step_id != "bluetooth_confirm",
                show_adapter=show_adapter,
            )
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
    def _async_read_view(self, user_input: dict[str, Any]) -> None:
        """Remember the view mode and the groups of the form."""
        if (mode := submitted_mode(user_input)) is not None:
            self._entity_mode = mode
        self._entity_groups = selected_groups(
            user_input, (SECTION_POWER, SECTION_STATUS), current=self._entity_groups
        )

    @callback
    def async_set_password(self, password: str) -> None:
        """Remember the password the user entered in the form."""
        self._password = password.strip()

    def _build_schema(
        self,
        selected: str | None,
        password: str,
        *,
        show_address: bool = True,
        show_adapter: bool = True,
    ) -> probatio.Schema:
        """Build the form fields with device, adapter and password."""
        self._async_collect_devices()
        devices = sorted(
            self._discovered.values(),
            key=lambda info: (
                not looks_like_jk_bms(
                    info.name, info.service_uuids or (), info.manufacturer_data
                ),
                (info.name or "").lower(),
            ),
        )
        schema: dict[Any, Any] = {}
        if not devices and not selected:
            raise NothingDiscoveredError
        if not show_address:
            pass
        elif self._free_address or self._attempts >= 3:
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
        # The scanner that reported the device wins over an earlier choice.
        preferred = self._preferred_adapter(selected)
        self._adapter_options = (
            self._async_adapter_options(selected, preferred) if show_adapter else []
        )
        if self._adapter_options:
            # A missing default leaves the field empty; fall back to the first
            # option (the scanner that reported the device or a local adapter).
            preferred = preferred or self._adapter_options[0][0]
            schema[probatio.Optional(CONF_ADAPTER, default=preferred)] = _select(
                self._adapter_options, preferred
            )
        suggested = self._name or self._default_name()
        schema[probatio.Required(CONF_NAME, default=suggested)] = TextSelector()
        if password:
            schema[probatio.Optional(CONF_PASSWORD, default=password)] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
        else:
            schema[probatio.Optional(CONF_PASSWORD)] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
        schema[probatio.Required(CONF_ENTITY_MODE, default=self._entity_mode)] = (
            view_selector()
        )
        # The default view can be extended by a few groups right away; the
        # expert mode shows them all and needs no list here.
        if self._entity_mode == DEFAULT_ENTITY_MODE:
            schema[
                probatio.Optional(
                    f"groups_{SECTION_POWER}", default=self._groups_of(SECTION_POWER)
                )
            ] = group_selector(SECTION_POWER)
            schema[
                probatio.Optional(
                    f"groups_{SECTION_STATUS}", default=self._groups_of(SECTION_STATUS)
                )
            ] = group_selector(SECTION_STATUS)
        return probatio.Schema(schema)

    def _groups_of(self, section: str) -> list[str]:
        """Return the selected groups of one section."""
        allowed = groups_for_section(section)
        return [group for group in self._entity_groups if group in allowed]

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

    def _async_adapter_options(
        self, address: str | None, preferred: str | None = None
    ) -> list[tuple[str, str]]:
        """Return the adapters and proxies, the preferred source first."""
        preferred = preferred or self._adapter
        options: dict[str, str] = {}
        local = self._local_adapter_sources()
        for source in self._async_device_sources(address):
            options[source] = adapter_label(source, local)
        for source in self._async_all_sources():
            options.setdefault(source, adapter_label(source, local))
        if preferred:
            options.setdefault(preferred, adapter_label(preferred, local))
        return sorted(
            options.items(),
            key=lambda item: (
                item[0].upper() != str(preferred or "").upper(),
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
        data: dict[str, Any] = {CONF_ADDRESS: self._address}
        if self._adapter:
            data[CONF_ADAPTER] = self._adapter
        name = self._name or self._title()
        if name:
            data[CONF_NAME] = name
        data[CONF_ENTITY_MODE] = self._entity_mode
        data[CONF_ENTITY_GROUPS] = list(self._entity_groups)
        return self.async_create_entry(
            title=name or self._title(),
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
    """Return the scanner sources of one bluetooth config entry.

    Home Assistant 2026.12 keeps neither the adapter name nor its MAC in the
    config entry: ``entry.title`` is ``Realtek Bluetooth Radio
    (A8:A0:92:DE:CD:66)`` and ``entry.unique_id`` is empty. The adapter device
    (``hci0 (A8:A0:92:DE:CD:66)``) carries the ``hci`` name and the bluetooth
    connection of its radio.
    """
    sources: set[str] = set()
    if match := re.search(r"hci\d+", str(entry.title or "")):
        sources.add(match.group())
    if entry.unique_id:
        sources.add(str(entry.unique_id))
    elif label_mac := _MAC_IN_TEXT.search(str(entry.title or "")):
        sources.add(label_mac.group())
    for device in _entry_devices(registry, entry):
        for connection in device.connections:
            if connection[0] == CONNECTION_BLUETOOTH:
                sources.add(connection[1])
                sources.add(f"{connection[1]}_adapter")
        # Proxies have no bluetooth connection, but MAC and alias in the name.
        if device.name and (label_mac := _MAC_IN_TEXT.search(device.name)):
            sources.add(label_mac.group())
        if device.name and (hci := re.search(r"hci\d+", device.name)):
            sources.add(hci.group())
    return sources


def _entry_devices(registry: Any, entry: Any) -> list[Any]:
    """Return the devices of a config entry without deprecated lookups."""
    lister = getattr(registry, "async_entries_for_config_entry", None)
    if callable(lister):
        return list(lister(entry.entry_id))
    all_devices = getattr(registry, "async_get_devices", None)
    if callable(all_devices):
        return list(all_devices(config_entry_id=entry.entry_id))
    for name in ("async_get_device_by_connection", "async_get_device_by_identifier"):
        lookup = getattr(registry, name, None)
        if callable(lookup) and entry.unique_id:
            # The key comes first, the config entry second.
            key = (
                (CONNECTION_BLUETOOTH, str(entry.unique_id))
                if name.endswith("connection")
                else (DOMAIN, str(entry.unique_id))
            )
            device = lookup(key, entry.entry_id)
            return [device] if device is not None else []
    if entry.unique_id:
        # Older releases only have the mapping lookup.
        device = registry.async_get_device(
            connections={(CONNECTION_BLUETOOTH, str(entry.unique_id))}
        )
        return [device] if device is not None else []
    return []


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
