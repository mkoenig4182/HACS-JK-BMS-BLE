"""The JK-BMS BLE integration."""

from __future__ import annotations

import logging
from functools import partial

from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import format_mac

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
    device = device_registry.async_get_device(
        connections={("bluetooth", coordinator.address)}
    )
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
