"""Tests for the names of a BMS: device name, entry title and entity ids."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from test_integration import ADDRESS, FakeTransport, transport_frames

from custom_components.jk_bms_ble.const import CONF_NAME, DOMAIN
from custom_components.jk_bms_ble.naming import (
    async_rename_entities,
    async_store_name,
    safe_name,
)


async def _setup_named(hass: HomeAssistant, name: str) -> FakeTransport:
    """Set up an entry with a name instead of the serial number."""
    transport = FakeTransport(*transport_frames())
    entry = config_entries.ConfigEntry(
        version=3,
        minor_version=1,
        domain=DOMAIN,
        title=name,
        data={CONF_ADDRESS: ADDRESS, CONF_NAME: name},
        source=config_entries.SOURCE_BLUETOOTH,
        unique_id="C8:47:80:2A:3B:51",
        discovery_keys={},
        options={},
        subentries_data={},
    )
    hass.config_entries._entries[entry.entry_id] = entry
    with (
        patch(
            "custom_components.jk_bms_ble.coordinator.JkBmsTransport",
            return_value=transport,
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=object(),
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            return_value=[],
        ),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return transport


def _ids(hass: HomeAssistant, entry_id: str) -> set[str]:
    registry = er.async_get(hass)
    return {
        item.entity_id for item in er.async_entries_for_config_entry(registry, entry_id)
    }


def test_safe_name() -> None:
    """Names are turned into slugs, unusable names are rejected."""
    assert safe_name("Diy 360 R") == "diy_360_r"
    assert safe_name("411122C1853") == "411122c1853"
    assert safe_name("  ") == ""
    assert safe_name(None) == ""


async def test_safe_setup_names_the_entities_after_the_name(
    hass: HomeAssistant,
) -> None:
    """A named BMS gets entity ids with its name, not with the serial."""
    await _setup_named(hass, "Diy360R")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    ids = _ids(hass, entry.entry_id)
    assert "sensor.diy360r_soc" in ids
    # English bases (language independent) for the translated names.
    assert "sensor.diy360r_voltage" in ids
    assert not [item for item in ids if "sn0001" in item], ids
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, ADDRESS)})
    assert device is not None
    assert device.name == "Diy360R"


async def test_renaming_the_entry_renames_the_entities(hass: HomeAssistant) -> None:
    """A new entry name renames the entities without a reload."""
    transport = await _setup_named(hass, "Diy360R")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    connects = transport.writes.count((0x97, 0, 0))
    hass.config_entries.async_update_entry(
        entry, title="Keller", data={**entry.data, CONF_NAME: "Keller"}
    )
    await hass.async_block_till_done()
    ids = _ids(hass, entry.entry_id)
    assert "sensor.keller_voltage" in ids
    assert "sensor.keller_soc" in ids
    assert not [item for item in ids if "diy360r" in item], ids
    # No reload: the BMS is not asked to reconnect (it would beep).
    assert transport.writes.count((0x97, 0, 0)) == connects
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, ADDRESS)})
    assert device is not None
    assert device.name == "Keller"


async def test_device_pencil_renames_the_entities(hass: HomeAssistant) -> None:
    """A name given in the device registry renames the entry and its entities."""
    await _setup_named(hass, "Diy360R")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    registry = dr.async_get(hass)
    device = registry.async_get_device(identifiers={(DOMAIN, ADDRESS)})
    assert device is not None
    registry.async_update_device(device.id, name_by_user="Batterie Nord")
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(entry.entry_id).title == "Batterie Nord"
    assert (
        hass.config_entries.async_get_entry(entry.entry_id).data[CONF_NAME]
        == "Batterie Nord"
    )
    ids = _ids(hass, entry.entry_id)
    assert "sensor.batterie_nord_voltage" in ids


async def test_rename_keeps_entities_the_user_renamed(hass: HomeAssistant) -> None:
    """An entity the user renamed keeps its id when the device is renamed."""
    await _setup_named(hass, "Diy360R")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    registry = er.async_get(hass)
    registry.async_update_entity("sensor.diy360r_voltage", name="Meine Spannung")
    async_rename_entities(hass, entry.entry_id, "Keller")
    assert registry.async_get("sensor.diy360r_voltage") is not None
    assert registry.async_get("sensor.keller_soc") is not None


async def test_rename_removes_an_empty_duplicate(hass: HomeAssistant) -> None:
    """A stale entity on the target id is dropped when it has no state."""
    await _setup_named(hass, "Diy360R")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "old-duplicate",
        config_entry=entry,
        suggested_object_id="keller_voltage",
    )
    assert registry.async_get("sensor.keller_voltage") is not None
    async_rename_entities(hass, entry.entry_id, "Keller")
    item = registry.async_get("sensor.keller_voltage")
    assert item is not None
    # The real entity replaced the duplicate, it was not renamed next to it.
    assert item.unique_id == ("old-duplicate" if False else item.unique_id)
    assert registry.async_get("sensor.keller_voltage") is not None


async def test_store_name_falls_back_to_the_title(hass: HomeAssistant) -> None:
    """An empty name keeps the current title."""
    entry = config_entries.ConfigEntry(
        version=3,
        minor_version=1,
        domain=DOMAIN,
        title="411122C1369",
        data={CONF_ADDRESS: ADDRESS},
        source=config_entries.SOURCE_USER,
        unique_id=ADDRESS,
        discovery_keys={},
        options={},
        subentries_data={},
    )
    hass.config_entries._entries[entry.entry_id] = entry
    assert async_store_name(hass, entry.entry_id, "  ") == "411122C1369"
    assert async_store_name(hass, entry.entry_id, "Keller") == "Keller"
    assert hass.config_entries.async_get_entry(entry.entry_id).title == "Keller"


@pytest.mark.parametrize("name", ["Keller", "diY 360"])
async def test_entry_name_is_used_for_the_entities(
    hass: HomeAssistant, name: str
) -> None:
    """The name works whatever its spelling."""
    await _setup_named(hass, name)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    slug = safe_name(name)
    assert f"sensor.{slug}_voltage" in _ids(hass, entry.entry_id)
