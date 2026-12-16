"""The JK-BMS BLE integration."""

from __future__ import annotations

import logging
from functools import partial
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_DEVICE_ID,
    ATTR_ENTITY_ID,
    CONF_ADDRESS,
    Platform,
)
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import (
    EVENT_DEVICE_REGISTRY_UPDATED,
    format_mac,
)

from .const import (
    CONF_ENTITY_GROUPS,
    CONF_ENTITY_MODE,
    CONF_NAME,
    DOMAIN,
    SERVICE_SYNC_CLOCK,
)
from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .naming import async_rename_entities
from .tiers import ALL_GROUPS, MODE_EXPERT
from .view import (
    async_apply_entity_view,
    async_describe_entities,
    async_watch_user_choices,
)

_LOGGER = logging.getLogger(__name__)

# Version of the config entry layout (and of the entity cleanup).
MIGRATION_VERSION = 6

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# The integration is set up from config entries only; async_setup registers the
# services. Hassfest requires a schema for an integration with async_setup.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Target of the services: a device of this integration or one of its entities.
DEVICE_SENSOR_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_DEVICE_ID): cv.ensure_list,
        vol.Optional(ATTR_ENTITY_ID): cv.ensure_list,
    },
    extra=vol.ALLOW_EXTRA,
)


# The integration is set up from config entries only; async_setup only
# registers the services.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Target of the services: a device of this integration or one of its entities.
DEVICE_SENSOR_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_DEVICE_ID): cv.ensure_list,
        vol.Optional(ATTR_ENTITY_ID): cv.ensure_list,
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, _config: dict[str, Any]) -> bool:
    """Register the services of the integration."""
    _async_register_service(hass)
    return True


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
    # Hide the entities that are not part of the selected view *before* they
    # are set up: Home Assistant then never creates their state.
    async_apply_entity_view(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Entities created in this run (new cells, first setup) follow the view.
    async_apply_entity_view(hass, entry)
    async_describe_entities(hass, entry.entry_id)
    # An entity the user enables by hand must not be hidden by the next setup.
    async_watch_user_choices(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    # Renaming the device (pencil icon) renames the entry and its entities.
    entry.async_on_unload(
        hass.bus.async_listen(
            EVENT_DEVICE_REGISTRY_UPDATED,
            partial(_async_on_device_update, hass),
        )
    )
    return True


@callback
def _async_register_service(hass: HomeAssistant) -> None:
    """Register the clock service once per Home Assistant run."""
    if hass.services.has_service(DOMAIN, SERVICE_SYNC_CLOCK):
        return

    async def _async_sync_clock(call: ServiceCall) -> None:
        entries: list[ConfigEntry] = []
        for device_id in list(call.data.get(ATTR_DEVICE_ID) or []):
            device = dr.async_get(hass).async_get(device_id)
            owner = _async_owner(device) if device is not None else None
            entry = hass.config_entries.async_get_entry(owner) if owner else None
            if entry is not None and entry.domain == DOMAIN:
                entries.append(entry)
        for entity in list(call.data.get(ATTR_ENTITY_ID) or []):
            item = er.async_get(hass).async_get(entity)
            entry = (
                hass.config_entries.async_get_entry(item.config_entry_id)
                if item is not None and item.config_entry_id
                else None
            )
            if entry is not None and entry.domain == DOMAIN:
                entries.append(entry)
        for entry in {item.entry_id: item for item in entries}.values():
            coordinator = getattr(entry, "runtime_data", None)
            if not isinstance(coordinator, JkBmsCoordinator):
                continue
            await coordinator.async_sync_clock_from_options(coordinator.hass_time())

    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_CLOCK,
        _async_sync_clock,
        schema=DEVICE_SENSOR_SCHEMA,
    )


def _async_owner(device: dr.DeviceEntry) -> str | None:
    """Return the config entry that owns a device.

    ``config_entry_id`` exists since 2026.12; older releases only have the
    (deprecated there) list of entries.
    """
    owner = getattr(device, "config_entry_id", None)
    if owner is not None:
        return owner
    entries = getattr(device, "config_entries", ())
    return next(iter(entries), None)


@callback
def _async_on_device_update(hass: HomeAssistant, event: Event[Any]) -> None:
    """Adopt a device name given in the device registry."""
    if event.data.get("action") != "update":
        return
    device_id = event.data.get("device_id")
    registry = dr.async_get(hass)
    device = registry.async_get(device_id) if device_id else None
    if device is None or device.name_by_user is None:
        return
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id != _async_owner(device):
            continue
        if entry.title == device.name_by_user:
            return
        hass.config_entries.async_update_entry(
            entry,
            title=device.name_by_user,
            data={**entry.data, CONF_NAME: device.name_by_user},
        )
        return


async def async_unload_entry(hass: HomeAssistant, entry: JkBmsConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


def _async_own_devices(hass: HomeAssistant, entry: ConfigEntry) -> list[dr.DeviceEntry]:
    """Return the devices of this entry.

    Home Assistant 2026.12 scopes identifiers and connections to a config
    entry (``async_get_devices`` / ``async_get_device_by_identifier``), the
    unscoped ``async_get_device`` is deprecated. Older releases only have the
    unscoped lookup, which is not deprecated there.
    """
    registry = dr.async_get(hass)
    identifier = (DOMAIN, format_mac(entry.data[CONF_ADDRESS]))
    lister = getattr(registry, "async_get_devices", None)
    if callable(lister):
        return [
            device
            for device in lister(
                identifiers={identifier}, config_entry_id=entry.entry_id
            )
            if device.config_entry_id == entry.entry_id
        ]
    lookup = getattr(registry, "async_get_device_by_identifier", None)
    if callable(lookup):
        # The identifier comes first, the config entry second.
        device = lookup(identifier, entry.entry_id)
        return [device] if device is not None else []
    legacy = getattr(registry, "async_get_device", None)
    device = legacy(identifiers={identifier}) if callable(legacy) else None
    return [device] if device is not None else []


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Prepare the entities of an older version for the batmon names."""
    if entry.version > MIGRATION_VERSION:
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
    if entry.version == 2:
        # Up to 0.6.4 the entity ids were built from the device name of the
        # moment ("411122c1853_diy361ah_charge"): the device was named like
        # that when the user set it up once. They are renamed to the current
        # name now (or removed when they are empty duplicates).
        async_rename_entities(hass, entry.entry_id, entry.title)
        hass.config_entries.async_update_entry(entry, version=3)
    if entry.version == 3:
        _async_migrate_v3_entities(hass, entry)
        hass.config_entries.async_update_entry(entry, version=4)
    if entry.version == 4:
        # 0.7.0 created new entities from the German display name; restore the
        # English base ids (existing legacy ids already match the target).
        async_rename_entities(hass, entry.entry_id, entry.title)
        hass.config_entries.async_update_entry(entry, version=5)
    if entry.version == 5:
        # Existing installs keep everything they have: the expert mode shows
        # every group. The default view is a choice of the user.
        hass.config_entries.async_update_entry(
            entry,
            version=MIGRATION_VERSION,
            data={
                **entry.data,
                CONF_ENTITY_MODE: MODE_EXPERT,
                CONF_ENTITY_GROUPS: list(ALL_GROUPS),
            },
        )
    return True


def _async_migrate_v3_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop the read-only capacity sensor and enable old default-off sensors."""
    address = format_mac(entry.data[CONF_ADDRESS])
    legacy_unique_id = f"{address}-nominal_capacity_settings"
    registry = er.async_get(hass)
    newly_enabled = ("charging_power", "discharging_power")
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.unique_id == legacy_unique_id and item.entity_id.startswith("sensor."):
            registry.async_remove(item.entity_id)
            continue
        suffix = item.unique_id.removeprefix(f"{address}-")
        # These were disabled by the integration in 0.6.x; enable them
        # unless the user disabled them explicitly.
        if item.disabled_by is er.RegistryEntryDisabler.INTEGRATION and (
            suffix in newly_enabled or suffix.startswith("cell_resistance_")
        ):
            registry.async_update_entity(item.entity_id, disabled_by=None)


async def _async_update_listener(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
) -> None:
    """React to a changed name or to changed options.

    A new name renames the entities at once; anything else (mode, interval,
    password) needs a reload of the connection.
    """
    coordinator = entry.runtime_data
    if isinstance(coordinator, JkBmsCoordinator):
        last = coordinator.config_title
        coordinator.config_title = entry.title
        if last != entry.title:
            # The name of the device follows the title, the entities are
            # renamed with the next setup; keep the link untouched here.
            coordinator.device_name = entry.title
            # The entities carry the device name in their friendly name and
            # sit next to an entry that may already be reloaded (options).
            if not hass.config_entries.async_entries(DOMAIN) or _async_own_devices(
                hass, entry
            ):
                async_rename_entities(hass, entry.entry_id, entry.title)
            return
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
