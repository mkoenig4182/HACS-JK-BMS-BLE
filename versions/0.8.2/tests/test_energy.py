"""Energy counters (kWh) integrated from the power of the BMS frames."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from test_integration import FakeTransport, _device_info_frame, _setup

from custom_components.jk_bms_ble.const import DOMAIN
from custom_components.jk_bms_ble.sensor import ENERGY_SENSORS


@pytest.fixture
def transport(cell_data_frame: bytes, settings_frame: bytes) -> FakeTransport:
    """Return the fake transport with the captured frames."""
    return FakeTransport(
        cell_data_frame, settings_frame, _device_info_frame(cell_data_frame)
    )


async def _advanced(coordinator, data, seconds: float) -> None:
    """Feed a frame that is ``seconds`` after the previous one."""
    if coordinator._energy_last_at is not None:
        coordinator._energy_last_at -= seconds
    coordinator._handle_cell_data(data)


async def test_energy_counters_integrate_power(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """1 kW for 36 s is 0.01 kWh; the sign decides the counter."""
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    base = coordinator.data
    charging = replace(base, power=1000.0)
    coordinator._handle_cell_data(charging)
    await _advanced(coordinator, charging, 36)
    assert round(coordinator.energy_charged, 3) == 0.01
    assert coordinator.energy_discharged == 0.0

    discharging = replace(base, power=-500.0)
    await _advanced(coordinator, discharging, 72)
    assert round(coordinator.energy_discharged, 3) == 0.01
    assert round(coordinator.energy_charged, 3) == 0.01


async def test_energy_counters_ignore_a_long_gap(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """A link down for minutes must not add the whole gap to the counter."""
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    coordinator.energy_charged = 0.0
    coordinator._energy_last_at = None
    charging = replace(coordinator.data, power=1000.0)
    coordinator._handle_cell_data(charging)
    await _advanced(coordinator, charging, 600)
    assert coordinator.energy_charged == 0.0


async def test_energy_sensors_carry_energy_attributes(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """Both counters are energy sensors with three decimals."""
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    coordinator.energy_charged = 1.5
    coordinator.energy_discharged = 2.25
    coordinator.async_set_updated_data(coordinator.data)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    items = {
        item.unique_id.rsplit("-", 1)[-1]: item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    charged = hass.states.get(items["energy_charged"])
    assert charged is not None
    assert float(charged.state) == 1.5
    assert charged.attributes["unit_of_measurement"] == "kWh"
    assert charged.attributes["device_class"] == "energy"
    assert charged.attributes["state_class"] == "total_increasing"
    assert {d.suggested_display_precision for d in ENERGY_SENSORS} == {3}
    discharged = hass.states.get(items["energy_discharged"])
    assert discharged is not None
    assert float(discharged.state) == 2.25


async def test_energy_counters_survive_a_reload(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """The counters are stored on disk and restored after the reload."""
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    coordinator.energy_charged = 1.234
    coordinator.energy_discharged = 5.678
    await coordinator._async_save_energy()
    with patch(
        "custom_components.jk_bms_ble.coordinator.JkBmsTransport",
        return_value=transport,
    ):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    reloaded = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert round(reloaded.energy_charged, 3) == 1.234
    assert round(reloaded.energy_discharged, 3) == 5.678
