"""Tests for the entity view (default/expert) and the entity tiers."""

from __future__ import annotations

import json
import pathlib
import time

import pytest
from homeassistant import config_entries
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from test_integration import (
    ADDRESS,
    FakeTransport,
    _device_info_frame,
    _setup,
    transport_frames,
)

import custom_components.jk_bms_ble as jk
from custom_components.jk_bms_ble import (
    binary_sensor,
    button,
    number,
    protocol,
    select,
    sensor,
    switch,
)
from custom_components.jk_bms_ble.const import (
    CONF_ADDRESS,
    CONF_ENTITY_GROUPS,
    CONF_ENTITY_MODE,
    DOMAIN,
)
from custom_components.jk_bms_ble.options_flow import JkBmsOptionsFlow
from custom_components.jk_bms_ble.tiers import (
    ALL_GROUPS,
    MODE_DEFAULT,
    MODE_EXPERT,
    TIER_CORE,
    TIER_GROUPS,
    TIER_STATICS,
    entity_tier,
    is_visible,
)
from custom_components.jk_bms_ble.view import (
    async_apply_entity_view,
    entry_mode,
    wants_visibility,
)

PLATFORMS = {
    "sensor": [item.key for item in sensor.SENSOR_TYPES]
    + [item.key for item in sensor.SETTINGS_SENSORS]
    + [item.key for item in sensor.ENERGY_SENSORS]
    + [sensor.CONNECTION_STATUS_DESCRIPTION.key, sensor.LAST_ERROR_DESCRIPTION.key]
    + [
        f"cell_{kind}_{index}"
        for index in range(1, 33)
        for kind in ("voltage", "resistance")
    ]
    + [f"wire_resistance_{index}" for index in range(1, 33)],
    "binary_sensor": [item.key for item in binary_sensor.BINARY_SENSORS],
    "switch": [item.key for item in switch.SWITCHES],
    "number": [item.key for item in number.NUMBER_TYPES],
    "select": [item.key for item in select.SELECT_TYPES],
}


def test_every_entity_has_exactly_one_tier() -> None:
    """No entity slips through without a decision."""
    for platform, keys in PLATFORMS.items():
        for key in keys:
            tier = entity_tier(platform, key)
            assert tier.tier in (TIER_CORE, TIER_GROUPS, TIER_STATICS), key
            if tier.tier == TIER_GROUPS:
                assert tier.group in ALL_GROUPS, key


def test_core_list_is_small_and_stable() -> None:
    """The default view is the agreed set, not the full frame."""
    core = {
        key
        for platform, keys in PLATFORMS.items()
        for key in keys
        if entity_tier(platform, key).tier == TIER_CORE
    }
    assert "total_voltage" in core
    assert "cell_voltage_1" in core
    assert "cell_voltage_8" in core
    assert "state_of_charge" in core
    assert "energy_charged" in core
    assert "charging_mosfet" in core  # switch, not the binary sensor
    for key in (
        "cell_voltage_9",
        "cell_resistance_1",
        "wire_resistance_1",
        "link_age",
        "frame_counter",
        "temperature_3",
    ):
        assert key not in core, key


def test_visibility_matrix() -> None:
    """Core is always visible, groups follow the mode, statics never."""
    core = entity_tier("sensor", "total_voltage")
    grouped = entity_tier("sensor", "cell_voltage_12")
    static = entity_tier("sensor", "frame_counter")
    assert is_visible(core, MODE_DEFAULT, ())
    assert is_visible(core, MODE_EXPERT, ())
    assert not is_visible(grouped, MODE_DEFAULT, ())
    assert is_visible(grouped, MODE_DEFAULT, ("battery_cells",))
    assert is_visible(grouped, MODE_EXPERT, ())
    assert not is_visible(static, MODE_DEFAULT, ())
    assert not is_visible(static, MODE_EXPERT, ())


async def test_default_view_disables_entities(hass: HomeAssistant) -> None:
    """The entry decides at setup which entities are visible."""
    cell_data, settings, _info = transport_frames()
    entry = await _setup(
        hass, FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    )
    registry = er.async_get(hass)
    by_entry = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert by_entry
    for item in by_entry:
        visible = wants_visibility(entry, item.domain, item.unique_id.split("-", 1)[-1])
        assert (item.disabled_by is None) is visible, item.entity_id


async def test_expert_mode_shows_everything_but_static(hass: HomeAssistant) -> None:
    """Expert shows every group; the raw values stay hidden."""
    cell_data, settings, _info = transport_frames()
    entry = await _setup(
        hass, FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    )
    registry = er.async_get(hass)
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_ENTITY_MODE: MODE_EXPERT, CONF_ENTITY_GROUPS: []},
    )
    assert entry_mode(entry) == MODE_EXPERT
    async_apply_entity_view(hass, entry)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        key = item.unique_id.split("-", 1)[-1]
        tier = entity_tier(item.domain, key)
        assert (item.disabled_by is None) is (tier.tier != TIER_STATICS), item.entity_id


async def test_user_choice_is_kept(hass: HomeAssistant) -> None:
    """An entity the user enabled by hand stays on in the default view."""
    cell_data, settings, _info = transport_frames()
    entry = await _setup(
        hass, FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    )
    registry = er.async_get(hass)
    target = f"{ADDRESS}-heating_current"
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, target)
    registry.async_update_entity(entity_id, disabled_by=None)
    async_apply_entity_view(hass, entry)
    assert registry.async_get(entity_id).disabled_by is None


async def test_migration_v5_keeps_everything_visible(hass: HomeAssistant) -> None:
    """Existing installs start in the expert mode instead of losing entities."""
    entry = config_entries.ConfigEntry(
        version=5,
        minor_version=1,
        domain=DOMAIN,
        title="Battery",
        data={CONF_ADDRESS: ADDRESS},
        source=config_entries.SOURCE_BLUETOOTH,
        unique_id="C8:47:80:2A:3B:51",
        discovery_keys={},
        options={},
        subentries_data={},
    )
    hass.config_entries._entries[entry.entry_id] = entry
    assert await jk.async_migrate_entry(hass, entry) is True
    assert entry.version == jk.MIGRATION_VERSION
    assert entry.data[CONF_ENTITY_MODE] == MODE_EXPERT
    assert set(entry.data[CONF_ENTITY_GROUPS]) == set(ALL_GROUPS)


@pytest.mark.parametrize("lang", ["de", "en"])
def test_every_entity_has_a_description(lang: str) -> None:
    """Every entity has a description text for the registry.

    Home Assistant rejects "description" inside the entity translations
    (hassfest), so the texts live in descriptions.json.
    """
    data = json.loads(
        pathlib.Path("custom_components/jk_bms_ble/descriptions.json").read_text()
    )[lang]
    for platform, keys in PLATFORMS.items():
        for key in keys:
            assert data.get(platform, {}).get(key), f"{lang}.{platform}.{key}"


def test_translations_use_only_the_allowed_entity_keys() -> None:
    """hassfest accepts name, state, state_attributes and unit only."""
    allowed = {"name", "state", "state_attributes", "unit_of_measurement"}
    for lang in ("strings", "translations/en", "translations/de"):
        data = json.loads(
            pathlib.Path(f"custom_components/jk_bms_ble/{lang}.json").read_text()
        )
        for platform, items in data["entity"].items():
            for key, value in items.items():
                assert set(value) <= allowed, f"{lang}.{platform}.{key}: {set(value)}"


def test_selector_options_are_plain_strings() -> None:
    """hassfest: selector options are translated names, not objects."""
    for lang in ("de", "en"):
        data = json.loads(
            pathlib.Path(
                f"custom_components/jk_bms_ble/translations/{lang}.json"
            ).read_text()
        )
        for name, selector in data["selector"].items():
            for option, value in selector["options"].items():
                assert isinstance(value, str), f"{lang}.{name}.{option}"


async def test_options_flow_stores_the_view(hass: HomeAssistant) -> None:
    """The options dialog switches the view and keeps the groups."""
    cell_data, settings, _info = transport_frames()
    entry = await _setup(
        hass, FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    )
    flow = JkBmsOptionsFlow(entry)
    flow.hass = hass
    flow.handler = entry.entry_id
    result = await flow.async_step_init()
    assert result["type"] == "form"
    fields = result["data_schema"].schema
    keys = [str(key) for key in fields]
    assert "entity_mode" in keys
    assert "groups_power" in keys
    assert "groups_analysis" in keys

    result = await flow.async_step_init(
        {
            "mode": "persistent",
            "interval": 60,
            "update_interval": 0,
            "mark_offline": True,
            "offline_after": 5,
            "name": "",
            "entity_mode": MODE_DEFAULT,
            "groups_power": ["battery_cells"],
            "groups_status": [],
            "groups_analysis": [],
            "groups_config": [],
        }
    )
    assert result["type"] == "create_entry"
    assert entry.data[CONF_ENTITY_MODE] == MODE_DEFAULT
    assert entry.data[CONF_ENTITY_GROUPS] == ["battery_cells"]
    # The view never ends up in the options.
    assert CONF_ENTITY_MODE not in result["data"]


async def test_clock_sync_writes_the_current_time(hass: HomeAssistant) -> None:
    """The clock button sends the Home Assistant time as 0x6C."""
    cell_data, settings, _info = transport_frames()
    info = bytearray(_device_info_frame(cell_data))
    info[163] |= 0x10  # the BMS reports a real-time clock
    info[299] = protocol.checksum(info[:299])
    transport = FakeTransport(cell_data, settings, bytes(info))
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    assert coordinator.device_info is not None
    assert coordinator.device_info.has_clock
    before = int(time.time())
    await coordinator.async_sync_clock()
    after = int(time.time())
    writes = [write for write in transport.writes if write[0] == 0x6C]
    assert len(writes) == 1
    written = writes[0][1] + protocol.JK_TIME_EPOCH
    assert before - 2 <= written <= after + 2


async def test_clock_sync_without_clock_is_refused(hass: HomeAssistant) -> None:
    """A BMS without a real-time clock refuses the command before writing."""
    cell_data, settings, _info = transport_frames()
    transport = FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    with pytest.raises(HomeAssistantError):
        await coordinator.async_sync_clock()
    assert not [write for write in transport.writes if write[0] == 0x6C]


def test_statistics_sensors_are_diagnostic() -> None:
    """Aging capacity, cycles, SOH and runtime live in the diagnostics."""
    for key in ("aged_capacity", "cycle_count", "state_of_health", "total_runtime"):
        description = next(item for item in sensor.SENSOR_TYPES if item.key == key)
        assert description.entity_category is EntityCategory.DIAGNOSTIC, key
        assert entity_tier("sensor", key).tier == TIER_CORE, key


def test_clock_button_is_a_config_entity() -> None:
    """The clock sync button is one-shot, hidden in the default view."""
    description = button.BUTTONS[0]
    assert description.entity_category is EntityCategory.CONFIG
    assert entity_tier("button", description.key) == entity_tier("number", "x")


async def test_clock_button_appears_once_the_identity_is_known(
    hass: HomeAssistant,
) -> None:
    """A BMS with a clock gets the button entity (registry entry)."""
    cell_data, settings, _info = transport_frames()
    info = bytearray(_device_info_frame(cell_data))
    info[163] |= 0x10  # the BMS reports a real-time clock
    info[299] = protocol.checksum(info[:299])
    entry = await _setup(hass, FakeTransport(cell_data, settings, bytes(info)))
    coordinator = entry.runtime_data
    coordinator._handle_device_info(protocol.decode_device_info(bytes(info)))
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{ADDRESS}-sync_clock")
    assert entity_id == "button.battery_sync_clock"


async def test_clock_button_is_shown_in_the_expert_view(hass: HomeAssistant) -> None:
    """The button appears only when the configuration group is visible."""
    cell_data, settings, _info = transport_frames()
    info = bytearray(_device_info_frame(cell_data))
    info[163] |= 0x10
    info[299] = protocol.checksum(info[:299])
    entry = await _setup(hass, FakeTransport(cell_data, settings, bytes(info)))
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_ENTITY_MODE: MODE_EXPERT}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{ADDRESS}-sync_clock")
    assert entity_id == "button.battery_sync_clock"
    assert hass.states.get(entity_id) is not None, "the clock button is not shown"


async def test_manual_enable_survives_a_reload(hass: HomeAssistant) -> None:
    """An entity the user enabled by hand stays visible in the default view."""
    cell_data, settings, _info = transport_frames()
    entry = await _setup(
        hass, FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    )
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{ADDRESS}-heating_current"
    )
    registry.async_update_entity(entity_id, disabled_by=None)
    await hass.async_block_till_done()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert registry.async_get(entity_id).disabled_by is None
    assert hass.states.get(entity_id) is not None


async def test_manual_disable_survives_a_reload(hass: HomeAssistant) -> None:
    """An entity the user disabled by hand stays hidden."""
    cell_data, settings, _info = transport_frames()
    entry = await _setup(
        hass, FakeTransport(cell_data, settings, _device_info_frame(cell_data))
    )
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{ADDRESS}-total_voltage"
    )
    registry.async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        er.async_get(hass).async_get(entity_id).disabled_by
        is er.RegistryEntryDisabler.USER
    )


async def test_sync_clock_service_is_registered(hass: HomeAssistant) -> None:
    """The clock service is registered with the integration (not the entry)."""
    await jk.async_setup(hass, {})
    assert hass.services.has_service(DOMAIN, "sync_clock")
