"""Writable settings, availability and diagnostics of the 0.7.0 entities."""

from __future__ import annotations

import json
import struct

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from test_integration import (
    ADDRESS,
    TEST_PASSWORD,
    FakeTransport,
    _ack_frame,
    _device_info_frame,
    _setup,
    transport_frames,
)

import custom_components.jk_bms_ble as jk
from custom_components.jk_bms_ble import async_migrate_entry, diagnostics, protocol
from custom_components.jk_bms_ble.config_flow import JkBmsConfigFlow
from custom_components.jk_bms_ble.const import CONF_ADDRESS, DOMAIN
from custom_components.jk_bms_ble.entity import OBJECT_ID_BASES, JkBmsEntity
from custom_components.jk_bms_ble.protocol import (
    NUMBER_SETTINGS,
    SETTINGS_BY_REGISTER,
    WRITABLE_SETTINGS,
)
from custom_components.jk_bms_ble.transport import JkBmsTransport


class SettingsTransport(FakeTransport):
    """Fake transport that updates a few writable settings in the frame."""

    async def async_send(self, register: int, value: int = 0, length: int = 0) -> None:
        """Record the write, acknowledge it and return a fresh settings frame."""
        self.writes.append((register, value, length))
        self._handle_notification(None, _ack_frame())
        frame = bytearray(self._settings)
        changed = False
        if register == protocol.REG_MAX_CHARGE_CURRENT:
            frame[50:54] = int(value).to_bytes(4, "little")
            changed = True
        elif register == protocol.REG_NOMINAL_CAPACITY:
            frame[130:134] = int(value).to_bytes(4, "little")
            changed = True
        elif register == protocol.REG_HEATING_SWITCH:
            self._set_control_bit(frame, 0, value)
            changed = True
        elif register == protocol.REG_PORT_MODE:
            self._set_control_bit(frame, 3, value)
            changed = True
        if changed:
            frame[299] = protocol.checksum(frame[:299])
            self._settings = bytes(frame)
            self._handle_notification(None, self._settings)

    @staticmethod
    def _set_control_bit(frame: bytearray, bit: int, value: int) -> None:
        controls = struct.unpack_from("<H", frame, 282)[0]
        controls = controls | (1 << bit) if int(value) else controls & ~(1 << bit)
        struct.pack_into("<H", frame, 282, controls)


def _transport() -> SettingsTransport:
    cell_data, settings, _info = transport_frames()
    return SettingsTransport(cell_data, settings, _device_info_frame(cell_data))


def _entity_ids(
    hass: HomeAssistant, entry: config_entries.ConfigEntry
) -> dict[str, str]:
    registry = er.async_get(hass)
    return {
        item.unique_id.rsplit("-", 1)[-1]: item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }


async def test_number_write_is_confirmed_by_readback(hass: HomeAssistant) -> None:
    """A number setting sends its raw value and shows the confirmed value."""
    transport = _transport()
    entry = await _setup(hass, transport)
    ids = _entity_ids(hass, entry)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": ids["max_charge_current"], "value": 42.5},
        blocking=True,
    )
    assert (protocol.REG_MAX_CHARGE_CURRENT, 42500, 4) in transport.writes
    assert float(hass.states.get(ids["max_charge_current"]).state) == pytest.approx(
        42.5
    )
    # The number has its own writable number entity, no old diagnostic duplicate.
    assert f"{ADDRESS}-nominal_capacity_settings" not in {
        item.unique_id
        for item in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if item.entity_id.startswith("sensor.")
    }


async def test_select_write_is_confirmed_by_readback(hass: HomeAssistant) -> None:
    """A select setting maps the option to the raw index and back."""
    transport = _transport()
    entry = await _setup(hass, transport)
    ids = _entity_ids(hass, entry)
    entity_id = ids["multiplexed_port_mode"]
    assert hass.states.get(entity_id).state == "CAN"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id, "option": "RS485"},
        blocking=True,
    )
    assert (protocol.REG_PORT_MODE, 1, 4) in transport.writes
    assert hass.states.get(entity_id).state == "RS485"


async def test_new_switch_write_is_confirmed_by_readback(hass: HomeAssistant) -> None:
    """A config switch writes its bit and reports the readback state."""
    transport = _transport()
    entry = await _setup(hass, transport)
    ids = _entity_ids(hass, entry)
    entity_id = ids["heating_switch"]
    assert hass.states.get(entity_id).state == "off"
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    assert (protocol.REG_HEATING_SWITCH, 1, 4) in transport.writes
    assert hass.states.get(entity_id).state == "on"


async def test_write_rejects_out_of_range_value(hass: HomeAssistant) -> None:
    """Metadata bounds block invalid values before anything reaches the BMS."""
    transport = _transport()
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    definition = SETTINGS_BY_REGISTER[protocol.REG_MAX_CHARGE_CURRENT]
    with pytest.raises(HomeAssistantError):
        await coordinator.async_write_setting(definition, 999999)
    assert not [write for write in transport.writes if write[0] == definition.register]


async def test_write_rejects_unsupported_command(hass: HomeAssistant) -> None:
    """A command missing from the BMS bitmask is refused without a write."""
    cell_data, settings, _info = transport_frames()
    info = bytearray(_device_info_frame(cell_data))
    # Only command 0x01 is marked as supported, 0x0C (max charge current) is not.
    info[150:182] = (1 << 0x01).to_bytes(32, "little")
    info[299] = protocol.checksum(info[:299])
    transport = SettingsTransport(cell_data, settings, bytes(info))
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    definition = SETTINGS_BY_REGISTER[protocol.REG_MAX_CHARGE_CURRENT]
    assert coordinator.device_info is not None
    assert not coordinator.device_info.supports_command(protocol.REG_MAX_CHARGE_CURRENT)
    with pytest.raises(HomeAssistantError):
        await coordinator.async_write_setting(definition, 50)
    assert not [write for write in transport.writes if write[0] == definition.register]


async def test_connection_status_and_last_error_are_always_available(
    hass: HomeAssistant,
) -> None:
    """Offline sensors stay available while measurements become unavailable."""
    transport = _transport()
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    ids = _entity_ids(hass, entry)
    status_id = ids["connection_status"]
    error_id = ids["last_error"]
    power_id = ids["power"]
    assert hass.states.get(status_id).state == "online"
    assert hass.states.get(error_id).state == "unknown"

    coordinator._async_mark_offline()
    await hass.async_block_till_done()
    status = hass.states.get(status_id)
    assert status.state == "offline"
    assert status.attributes["last_error"] == "no data"
    assert status.attributes["last_data_at"] is not None
    assert status.attributes["offline_after"] == coordinator.offline_after
    assert hass.states.get(error_id).state == "no data"
    assert hass.states.get(power_id).state == "unavailable"

    coordinator._handle_cell_data(coordinator.data)
    await hass.async_block_till_done()
    assert hass.states.get(status_id).state == "online"
    assert hass.states.get(error_id).state == "unknown"


async def test_transport_ack_reports_status() -> None:
    """The real transport only accepts ACK status 0x01 as success."""
    transport = JkBmsTransport()

    async def _send(status: int) -> None:
        transport._handle_notification(None, _ack_frame(status))

    transport.async_send = lambda *args, **kwargs: _send(0x01)
    assert await transport.async_send_with_ack(0x1F, 1, 4) is True
    transport.async_send = lambda *args, **kwargs: _send(0x02)
    assert await transport.async_send_with_ack(0x1F, 1, 4) is False

    async def _silent(*args, **kwargs) -> None:
        return None

    transport.async_send = _silent
    assert await transport.async_send_with_ack(0x1F, 1, 4, ack_timeout=0.01) is False


async def test_diagnostics_redacts_password_and_frame(hass: HomeAssistant) -> None:
    """Neither the device info field nor the raw frame leaks the password."""
    transport = _transport()
    entry = await _setup(hass, transport)
    transport._last_frame = transport._info
    result = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert result["device_info"]["settings_password"] == "**REDACTED**"
    assert result["last_frame"] is not None
    assert TEST_PASSWORD.encode().hex() not in result["last_frame"].replace(" ", "")
    assert TEST_PASSWORD not in json.dumps(result)


async def test_migration_removes_old_capacity_sensor(hass: HomeAssistant) -> None:
    """Version 3 drops the old read-only capacity sensor registry entry."""
    entry = config_entries.ConfigEntry(
        version=3,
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
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{ADDRESS}-nominal_capacity_settings",
        config_entry=entry,
        suggested_object_id="battery_configured_capacity",
    )
    assert old is not None
    resistance = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{ADDRESS}-cell_resistance_1",
        config_entry=entry,
        suggested_object_id="battery_cell_resistance_1",
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    user_disabled = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{ADDRESS}-charging_power",
        config_entry=entry,
        suggested_object_id="battery_charging_power",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert await async_migrate_entry(hass, entry) is True
    assert entry.version == 6
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{ADDRESS}-nominal_capacity_settings"
        )
        is None
    )
    assert registry.async_get(resistance.entity_id).disabled_by is None
    assert (
        registry.async_get(user_disabled.entity_id).disabled_by
        is er.RegistryEntryDisabler.USER
    )


def test_every_writable_setting_matches_the_decoder() -> None:
    """Every description references an existing SettingDefinition and field."""
    assert len({item.key for item in WRITABLE_SETTINGS}) == len(WRITABLE_SETTINGS)
    assert len({item.register for item in WRITABLE_SETTINGS}) == len(WRITABLE_SETTINGS)
    for item in NUMBER_SETTINGS:
        assert item.kind == "number"
        assert hasattr(protocol.Settings(), item.field), item.key


def test_entity_suggests_english_object_id_base() -> None:
    """The suggested object id ignores the active language."""
    entity = object.__new__(JkBmsEntity)
    entity._object_id_key = "connection_status"
    assert entity.suggested_object_id == "Connection status"
    assert JkBmsEntity.suggested_object_id is not Entity.suggested_object_id


async def test_migration_v4_renames_localized_entity_ids(hass: HomeAssistant) -> None:
    """Version 4 renames 0.7.0 entities created from localized names."""
    entry = config_entries.ConfigEntry(
        version=4,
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
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{ADDRESS}-connection_status",
        config_entry=entry,
        suggested_object_id="battery_verbindungsstatus",
        translation_key="connection_status",
    )
    assert old.entity_id == "sensor.battery_verbindungsstatus"
    assert await async_migrate_entry(hass, entry) is True
    assert entry.version == 6
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{ADDRESS}-connection_status")
        == "sensor.battery_connection_status"
    )


def test_config_flow_version_matches_migration_version() -> None:
    """Home Assistant only calls the migration handler on a version mismatch."""
    assert JkBmsConfigFlow.VERSION == jk.MIGRATION_VERSION == 6
    assert OBJECT_ID_BASES["connection_status"] == "Connection status"
