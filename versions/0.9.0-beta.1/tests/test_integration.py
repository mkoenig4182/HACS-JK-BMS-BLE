"""End-to-end tests with a faked BLE transport.

The frames are the real ones captured from a JK BMS, only the bluetooth link
is replaced by a fake.
"""

from __future__ import annotations

import asyncio
import pathlib
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

import custom_components.jk_bms_ble as jk
from custom_components.jk_bms_ble import async_migrate_entry, protocol
from custom_components.jk_bms_ble.const import (
    CONF_INTERVAL,
    CONF_MARK_OFFLINE,
    CONF_MODE,
    CONF_OFFLINE_AFTER,
    CONF_PASSWORD,
    DEFAULT_MARK_OFFLINE,
    DEFAULT_OFFLINE_AFTER,
    DOMAIN,
    MODE_INTERVAL,
)
from custom_components.jk_bms_ble.transport import JkBmsTransport

ADDRESS = "c8:47:80:2a:3b:51"
TEST_PASSWORD = "123456"


class FakeTransport(JkBmsTransport):
    """Transport double that replays the captured frames."""

    def __init__(self, cell_data: bytes, settings: bytes, info: bytes) -> None:
        """Store the frames to replay."""
        super().__init__()
        self._cell_data = cell_data
        self._settings = settings
        self._info = info
        self.writes: list[tuple[int, int, int]] = []
        self.reject_writes = False
        self._is_connected = False

    @property
    def connected(self) -> bool:
        """Report the fake link state."""
        return self._is_connected

    async def async_connect(
        self, ble_device, name=None, disconnected_callback=None, refresh_device=None
    ):
        """Simulate a connect and the handshake frames."""
        self._is_connected = True
        for frame in (self._info, self._settings, self._cell_data):
            self._handle_notification(None, frame)

    async def async_disconnect(self) -> None:
        """Simulate a disconnect."""
        self._is_connected = False

    async def async_send_with_ack(
        self,
        register: int,
        value: int = 0,
        length: int = 0,
        ack_timeout: float = 5.0,
        *,
        accepted: tuple[int, ...] = (0x01,),
    ) -> bool:
        """Record the write and simulate the acknowledgement."""
        if self.reject_writes and register in (
            protocol.REG_CHARGING_SWITCH,
            protocol.REG_DISCHARGING_SWITCH,
            protocol.REG_BALANCER_SWITCH,
        ):
            self.writes.append((register, value, length))
            return False
        await self.async_send(register, value, length)
        return True

    async def async_send(self, register: int, value: int = 0, length: int = 0) -> None:
        """Record writes, acknowledge them and answer switch writes."""
        self.writes.append((register, value, length))
        self._handle_notification(None, _ack_frame())
        if register in (
            protocol.REG_CHARGING_SWITCH,
            protocol.REG_DISCHARGING_SWITCH,
            protocol.REG_BALANCER_SWITCH,
        ):
            frame = bytearray(self._settings)
            if register == protocol.REG_CHARGING_SWITCH:
                offset = 118
            elif register == protocol.REG_DISCHARGING_SWITCH:
                offset = 122
            else:
                offset = 126
            frame[offset : offset + 4] = int(value).to_bytes(4, "little")
            frame[299] = protocol.checksum(frame[:299])
            self._settings = bytes(frame)
            self._handle_notification(None, self._settings)


def _ack_frame(status: int = 0x01) -> bytes:
    """Build a command acknowledgement (register 0xC8, status in byte 6)."""
    frame = bytearray(protocol.COMMAND_LEN)
    frame[0:4] = protocol.COMMAND_HEADER
    frame[4] = protocol.ACK_READY
    frame[5] = 0x01
    frame[6] = status
    frame[19] = protocol.checksum(frame[:19])
    return bytes(frame)


def _device_info_frame(cell_data: bytes) -> bytes:
    frame = bytearray(cell_data)
    frame[4] = protocol.FRAME_DEVICE_INFO
    for offset, end, text in (
        (6, 22, "JK_B2A8S20P"),
        (22, 30, "11.XA"),
        (30, 38, "11.48"),
        (46, 62, "Battery"),
        (78, 86, "230915"),
        (86, 102, "SN0001"),
    ):
        frame[offset:end] = text.encode().ljust(end - offset, b"\x00")
    # The settings password of the BMS (frame offsets 118..134).
    frame[118:134] = TEST_PASSWORD.encode().ljust(16, b"\x00")
    # No supported commands bitmask: the BMS treats writes as allowed.
    frame[150:182] = bytes(32)
    frame[298] = 0
    frame[299] = protocol.checksum(frame[:299])
    return bytes(frame)


@pytest.fixture
def transport(cell_data_frame: bytes, settings_frame: bytes) -> FakeTransport:
    """Return the fake transport."""
    return FakeTransport(
        cell_data_frame, settings_frame, _device_info_frame(cell_data_frame)
    )


async def _setup(
    hass: HomeAssistant,
    transport: FakeTransport,
    options: dict | None = None,
):
    entry = config_entries.ConfigEntry(
        version=2,
        minor_version=1,
        domain=DOMAIN,
        title="Battery",
        data={CONF_ADDRESS: ADDRESS},
        source=config_entries.SOURCE_BLUETOOTH,
        unique_id="C8:47:80:2A:3B:51",
        discovery_keys={},
        options=options or {},
        subentries_data={},
    )
    with (
        patch(
            "custom_components.jk_bms_ble.coordinator.JkBmsTransport",
            return_value=transport,
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=object(),
        ),
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
    return entry


def _state(hass: HomeAssistant, entity_id: str):
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def test_entities_are_created(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """All sensors, binary sensors and switches exist for a discovered device."""
    await _setup(hass, transport)
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(
        registry, hass.config_entries.async_entries(DOMAIN)[0].entry_id
    )
    keys = {entry.unique_id.split("-", 1)[-1] for entry in entities if entry.unique_id}
    assert "total_voltage" in keys
    assert "cell_voltage_1" in keys
    assert "cell_voltage_8" in keys
    assert "cell_voltage_32" not in keys
    assert "balancer" in keys
    # batmon names: the entity ids follow them
    assert "num_samples" in keys
    assert "aged_capacity" in keys


async def test_device_is_linked_to_the_mac(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """The HA device carries the MAC as a bluetooth connection."""
    await _setup(hass, transport)
    registry = dr.async_get(hass)
    devices = [
        device
        for device in registry.devices.values()
        if device.connections == {("bluetooth", "c8:47:80:2a:3b:51")}
    ]
    assert devices, [device.connections for device in registry.devices.values()]
    device = devices[0]
    assert device.model == "JK_B2A8S20P"
    assert device.sw_version == "11.48"
    # The device is named after the entry (serial unless the user named it).
    assert device.name == "Battery"
    assert device.name_by_user is None
    assert device.serial_number == "SN0001"


async def test_states(hass: HomeAssistant, transport: FakeTransport) -> None:
    """States of the recognisable entities are decoded from the frame."""
    await _setup(hass, transport)
    registry = er.async_get(hass)
    entry_id = hass.config_entries.async_entries(DOMAIN)[0].entry_id
    ids = {
        entity.unique_id.split("-", 1)[-1]: entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, entry_id)
    }
    data = protocol.decode_cell_data(transport._cell_data)
    assert float(_state(hass, ids["total_voltage"])) == pytest.approx(
        data.total_voltage, abs=0.001
    )
    assert float(_state(hass, ids["cell_voltage_1"])) == pytest.approx(
        data.cell_voltages[0], abs=0.001
    )
    assert int(_state(hass, ids["state_of_charge"])) == data.state_of_charge
    assert _state(hass, ids["discharging"]) in ("on", "off")
    assert _state(hass, ids["fault"]) == "off"


async def test_switch_writes_register(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """A switch writes the register and reads the new state back."""
    await _setup(hass, transport, {CONF_PASSWORD: TEST_PASSWORD})

    registry = er.async_get(hass)
    entry_id = hass.config_entries.async_entries(DOMAIN)[0].entry_id
    entities = {
        entity.unique_id.split("-", 1)[-1]: entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, entry_id)
    }
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": entities["balancer"]}, blocking=True
    )
    assert (protocol.REG_BALANCER_SWITCH, 0, 4) in transport.writes
    assert _state(hass, entities["balancer"]) == "off"
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entities["balancer"]}, blocking=True
    )
    assert _state(hass, entities["balancer"]) == "on"


async def test_switch_with_wrong_password(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """A password that does not match the one in the BMS blocks the write."""
    await _setup(hass, transport, {CONF_PASSWORD: "999999"})
    with pytest.raises(HomeAssistantError):
        await transport_coordinator(hass).async_write_switch(
            protocol.REG_BALANCER_SWITCH, enabled=False
        )
    assert not [
        write for write in transport.writes if write[0] == protocol.REG_BALANCER_SWITCH
    ]


async def test_rejected_write(hass: HomeAssistant) -> None:
    """A refused write raises an error and sends no blind retry."""

    class RejectingTransport(FakeTransport):
        async def async_send(self, register, value=0, length=0):
            self.writes.append((register, value, length))
            rejected = register in (
                protocol.REG_CHARGING_SWITCH,
                protocol.REG_DISCHARGING_SWITCH,
                protocol.REG_BALANCER_SWITCH,
            )
            self._handle_notification(None, _ack_frame(0x02 if rejected else 0x01))
            if rejected:
                # The BMS reports the old state back, it did not change.
                self._handle_notification(None, self._settings)

    transport = RejectingTransport(*transport_frames())
    await _setup(hass, transport)
    coordinator = transport_coordinator(hass)
    # The switch is currently on (settings frame), turning it off is refused.
    assert coordinator.switch_state(protocol.REG_BALANCER_SWITCH) is True
    with pytest.raises(HomeAssistantError):
        await coordinator.async_write_switch(
            protocol.REG_BALANCER_SWITCH, enabled=False
        )
    assert (protocol.REG_BALANCER_SWITCH, 0, 4) in transport.writes


async def test_switch_write_ignores_a_stale_known_state(hass: HomeAssistant) -> None:
    """A switch HA believes to be on is written anyway when turning it off."""

    class IgnoringTransport(FakeTransport):
        """Drops switch writes like a BMS that did not take a command."""

        async def async_send(self, register, value=0, length=0):
            if register in (
                protocol.REG_CHARGING_SWITCH,
                protocol.REG_DISCHARGING_SWITCH,
                protocol.REG_BALANCER_SWITCH,
            ):
                self.writes.append((register, value, length))
                self._handle_notification(None, _ack_frame())
                return
            await super().async_send(register, value, length)

    transport = IgnoringTransport(*transport_frames())
    await _setup(hass, transport)
    coordinator = transport_coordinator(hass)
    assert coordinator.switch_state(protocol.REG_DISCHARGING_SWITCH) is True
    with pytest.raises(HomeAssistantError):
        await coordinator.async_write_switch(
            protocol.REG_DISCHARGING_SWITCH, enabled=False
        )
    writes = [
        write
        for write in transport.writes
        if write[0] == protocol.REG_DISCHARGING_SWITCH
    ]
    # Unconfirmed writes are repeated once, no endless retry loop.
    assert writes == [(protocol.REG_DISCHARGING_SWITCH, 0, 4)] * 2
    # The read request asks for the settings frame, never for 0x97 only.
    assert (protocol.CMD_CELL_INFO, 0, 0) in transport.writes


async def test_switch_write_is_sent_even_if_home_assistant_thinks_it_is_on(
    hass: HomeAssistant,
) -> None:
    """The BMS state, not the entity state, decides whether a write is needed."""
    transport = FakeTransport(*transport_frames())
    await _setup(hass, transport)
    coordinator = transport_coordinator(hass)
    await coordinator.async_write_switch(
        protocol.REG_CHARGING_SWITCH,
        enabled=coordinator.switch_state(protocol.REG_CHARGING_SWITCH),
    )
    # Switching to the known state still writes: no state is trusted.
    assert (protocol.REG_CHARGING_SWITCH, 1, 4) in transport.writes


def transport_coordinator(hass: HomeAssistant):
    """Return the coordinator of the test entry."""
    return hass.config_entries.async_entries(DOMAIN)[0].runtime_data


def transport_frames() -> tuple[bytes, bytes, bytes]:
    """Return the captured frames used by the fake transport."""
    frames = pathlib.Path(__file__).parent / "frames"
    cell_data = bytes.fromhex((frames / "cell_data.hex").read_text().strip())
    settings = bytes.fromhex((frames / "settings.hex").read_text().strip())
    return cell_data, settings, _device_info_frame(cell_data)


def test_own_devices_uses_the_scoped_registry_api() -> None:
    """HA 2026.12 devices are looked up per config entry, no deprecated call."""
    calls: list[tuple[str, object]] = []

    class Device:
        id = "device-1"
        config_entry_id = "entry-1"

    class Registry:
        def async_get_devices(self, **kwargs):
            calls.append(("async_get_devices", kwargs))
            return [Device()]

        def async_get_device(self, **_kwargs):  # pragma: no cover - must not run
            calls.append(("async_get_device", None))

    entry = type(
        "Entry",
        (),
        {"entry_id": "entry-1", "data": {"address": "c8:47:80:2a:3b:51"}},
    )()
    with patch.object(jk, "dr", type("DR", (), {"async_get": lambda hass: Registry()})):
        devices = jk._async_own_devices(None, entry)
    assert [device.id for device in devices] == ["device-1"]
    assert [name for name, _ in calls] == ["async_get_devices"]
    assert calls[0][1] == {
        "identifiers": {("jk_bms_ble", "c8:47:80:2a:3b:51")},
        "config_entry_id": "entry-1",
    }


def test_own_devices_falls_back_to_the_identifier_lookup() -> None:
    """Older 2026 releases take identifier and config entry in that order."""
    calls: list[tuple[object, object]] = []

    class Registry:
        def async_get_device_by_identifier(self, identifier, entry_id):
            calls.append((identifier, entry_id))
            return type("D", (), {"id": "device-1"})()

    entry = type(
        "Entry",
        (),
        {"entry_id": "entry-1", "data": {"address": "c8:47:80:2a:3b:51"}},
    )()
    with patch.object(jk, "dr", type("DR", (), {"async_get": lambda hass: Registry()})):
        devices = jk._async_own_devices(None, entry)
    assert [device.id for device in devices] == ["device-1"]
    assert calls == [(("jk_bms_ble", "c8:47:80:2a:3b:51"), "entry-1")]


async def test_options_flow(hass: HomeAssistant, transport: FakeTransport) -> None:
    """The options flow stores mode and interval."""
    entry = await _setup(hass, transport)
    with patch(
        "custom_components.jk_bms_ble.coordinator.JkBmsTransport",
        return_value=transport,
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_MODE: MODE_INTERVAL,
                CONF_INTERVAL: 120,
                CONF_MARK_OFFLINE: True,
                CONF_OFFLINE_AFTER: 15,
                CONF_PASSWORD: "",
            },
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MODE] == MODE_INTERVAL
    assert entry.options[CONF_INTERVAL] == 120
    assert entry.options[CONF_OFFLINE_AFTER] == 15


async def test_entities_become_unavailable_without_data(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """Without fresh frames the entities are unavailable after the grace period."""
    entry = await _setup(
        hass,
        transport,
        {CONF_MARK_OFFLINE: True, CONF_OFFLINE_AFTER: 1},
    )
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    ids = {
        entity.unique_id.split("-", 1)[-1]: entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert coordinator.available is True
    assert coordinator.offline_after == 60
    entity_id = ids["power"]
    assert _state(hass, entity_id) != "unavailable"

    coordinator._async_mark_offline()
    await hass.async_block_till_done()
    assert coordinator.available is False
    assert coordinator.last_error == "no data"
    assert _state(hass, entity_id) == "unavailable"

    # a new frame brings the values back
    coordinator._handle_cell_data(coordinator.data)
    await hass.async_block_till_done()
    assert coordinator.available is True
    assert _state(hass, entity_id) != "unavailable"


async def test_without_mark_offline_entities_stay(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """The option off keeps the last values, also in the interval mode."""
    entry = await _setup(
        hass,
        transport,
        {CONF_MARK_OFFLINE: False, CONF_MODE: MODE_INTERVAL, CONF_INTERVAL: 60},
    )
    coordinator = entry.runtime_data
    assert DEFAULT_MARK_OFFLINE is True
    assert DEFAULT_OFFLINE_AFTER == 5
    assert coordinator.available is True
    assert coordinator.offline_after >= 120


async def test_unload(hass: HomeAssistant, transport: FakeTransport) -> None:
    """Unloading stops the link and disconnects."""
    entry = await _setup(hass, transport)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert transport.connected is False


async def test_stop_cancels_link(hass: HomeAssistant, transport: FakeTransport) -> None:
    """The background link ends when the entry is unloaded."""
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    await coordinator.async_stop()
    await asyncio.sleep(0)
    assert coordinator._link_task is None


async def test_migration_drops_old_entities_and_keeps_user_name(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """Version 2 renames the entities; a name given by the user is kept."""
    entry = config_entries.ConfigEntry(
        version=1,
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
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, ADDRESS)},
        name="Old name",
    )
    entity_registry.async_get_or_create(
        "sensor", DOMAIN, f"{ADDRESS}-total_voltage", config_entry=entry
    )
    assert await async_migrate_entry(hass, entry) is True
    # Version 1 is migrated up to the current layout.
    assert entry.version == jk.MIGRATION_VERSION
    assert er.async_entries_for_config_entry(entity_registry, entry.entry_id) == []
    # The migration keeps the name without a serial known (set by the entry).
    assert device_registry.async_get(device.id).name_by_user is None


async def test_migration_keeps_the_name_of_the_user(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """A device the user renamed keeps its name during the migration."""
    entry = config_entries.ConfigEntry(
        version=1,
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
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, ADDRESS)},
        name="Old name",
    )
    device_registry.async_update_device(device.id, name_by_user="Wohnzimmer")
    assert await async_migrate_entry(hass, entry) is True
    assert device_registry.async_get(device.id).name_by_user == "Wohnzimmer"
