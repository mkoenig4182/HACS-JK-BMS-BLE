"""End-to-end tests with a faked BLE transport.

The frames are the real ones captured from a JK BMS, only the bluetooth link
is replaced by a fake.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.jk_bms_ble import protocol
from custom_components.jk_bms_ble.const import (
    CONF_INTERVAL,
    CONF_MODE,
    DOMAIN,
    MODE_INTERVAL,
)
from custom_components.jk_bms_ble.transport import JkBmsTransport

ADDRESS = "c8:47:80:2a:3b:51"


class FakeTransport(JkBmsTransport):
    """Transport double that replays the captured frames."""

    def __init__(self, cell_data: bytes, settings: bytes, info: bytes) -> None:
        """Store the frames to replay."""
        super().__init__()
        self._cell_data = cell_data
        self._settings = settings
        self._info = info
        self.writes: list[tuple[int, int, int]] = []
        self._is_connected = False

    @property
    def connected(self) -> bool:
        """Report the fake link state."""
        return self._is_connected

    async def async_connect(self, ble_device, name=None, disconnected_callback=None):
        """Simulate a connect and the handshake frames."""
        self._is_connected = True
        for frame in (self._info, self._settings, self._cell_data):
            self._handle_notification(None, frame)

    async def async_disconnect(self) -> None:
        """Simulate a disconnect."""
        self._is_connected = False

    async def async_send(self, register: int, value: int = 0, length: int = 0) -> None:
        """Record writes and answer switch writes with a settings frame."""
        self.writes.append((register, value, length))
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
    frame[298] = 0
    frame[299] = protocol.checksum(frame[:299])
    return bytes(frame)


@pytest.fixture
def transport(cell_data_frame: bytes, settings_frame: bytes) -> FakeTransport:
    """Return the fake transport."""
    return FakeTransport(
        cell_data_frame, settings_frame, _device_info_frame(cell_data_frame)
    )


async def _setup(hass: HomeAssistant, transport: FakeTransport, options=None):
    entry = config_entries.ConfigEntry(
        version=1,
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
            "custom_components.jk_bms_ble.coordinator.async_ble_device_from_address",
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
    assert device.model == "JK_B2A8S20P"
    assert device.sw_version == "11.48"
    assert device.name == "Battery"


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
    """Turning a switch writes the register and confirms through the settings frame."""
    await _setup(hass, transport)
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
            result["flow_id"], {CONF_MODE: MODE_INTERVAL, CONF_INTERVAL: 120}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MODE] == MODE_INTERVAL
    assert entry.options[CONF_INTERVAL] == 120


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
