"""The JK-BMS BLE integration."""

from __future__ import annotations

import logging
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import format_mac

from .const import DOMAIN
from .coordinator import JkBmsConfigEntry, JkBmsCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: JkBmsConfigEntry) -> bool:
    """Set up a JK BMS from a config entry."""
    address = format_mac(entry.data[CONF_ADDRESS])
    # The entry title is the serial number once the BMS answered.
    coordinator = JkBmsCoordinator(hass, entry, address, entry.title)
    entry.runtime_data = coordinator
    # Update the device registry with model, versions and serial number once
    # the identification frame arrived.
    entry.async_on_unload(
        coordinator.async_add_info_listener(
            partial(_async_update_device, hass, entry, coordinator)
        )
    )
    await coordinator.async_start()
    _async_update_device(hass, entry, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: JkBmsConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


def _async_own_devices(hass: HomeAssistant, entry: ConfigEntry) -> list[dr.DeviceEntry]:
    """Return the devices of this entry.

    Newer Home Assistant versions offer a lookup by identifier; older ones only
    the generic one, which is deprecated since 2026.12 but still the only way
    there. The feature check keeps the log free of deprecation warnings.
    """
    registry = dr.async_get(hass)
    identifier = (DOMAIN, format_mac(entry.data[CONF_ADDRESS]))
    devices: list[dr.DeviceEntry] = []
    lookup = getattr(registry, "async_get_device_by_identifier", None)
    found = (
        lookup(entry.entry_id, identifier) if callable(lookup) else None
    ) or getattr(registry, "async_get_device", None)
    device = found(identifiers={identifier}) if callable(found) else None
    if device is not None:
        devices.append(device)
    return [item for item in devices if entry.entry_id in item.config_entries]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Prepare the entities of an older version for the batmon names."""
    if entry.version > 2:
        return False
    if entry.version == 1:
        # The entity names changed once (batmon compatible names). Entities keep
        # the id they already have, so the old ones are dropped and created anew
        # with the new names. No stored state is lost, statistics keep their
        # values under the old id.
        registry = er.async_get(hass)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id):
            registry.async_remove(item.entity_id)
        device_registry = dr.async_get(hass)
        for device in _async_own_devices(hass, entry):
            # The device is named after its serial number now; an unnamed or
            # old named device gets the serial, a name of the user stays.
            if device.name_by_user is None and device.serial_number:
                device_registry.async_update_device(
                    device.id, name=device.serial_number
                )
        hass.config_entries.async_update_entry(entry, version=2)
    return True


async def _async_update_listener(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
) -> None:
    """Reload the entry when the options changed."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _async_update_device(
    hass: HomeAssistant, entry: JkBmsConfigEntry, coordinator: JkBmsCoordinator
) -> None:
    """Store the identification of the BMS in the device registry."""
    info = coordinator.device_info
    if info is None:
        return
    device_registry = dr.async_get(hass)
    # The identifier of this entry only: connections are not unique across
    # entries (an old batmon device carries the same bluetooth address).
    device = next(iter(_async_own_devices(hass, entry)), None)
    if device is None:
        return
    changes: dict[str, str] = {}
    if info.model and device.model != info.model:
        changes["model"] = info.model
    if info.hardware_version and device.hw_version != info.hardware_version:
        changes["hw_version"] = info.hardware_version
    if info.software_version and device.sw_version != info.software_version:
        changes["sw_version"] = info.software_version
    if info.serial_number and device.serial_number != info.serial_number:
        changes["serial_number"] = info.serial_number
    if changes:
        device_registry.async_update_device(device.id, **changes)
