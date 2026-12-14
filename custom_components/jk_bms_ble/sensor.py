"""Sensor platform for the JK-BMS BLE integration."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity
from .protocol import MAX_CELLS, CellData, DeviceInfo, Settings

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0

DEVICE_INFO_KEYS = {"model", "hw_version", "sw_version", "serial_number"}


@dataclass(frozen=True, kw_only=True)
class JkBmsSensorDescription(SensorEntityDescription):
    """Describe a JK BMS sensor."""

    value_fn: Callable[[CellData], float | int | str | None]
    dynamic: bool = False


SENSOR_TYPES: tuple[JkBmsSensorDescription, ...] = (
    JkBmsSensorDescription(
        key="total_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: data.total_voltage,
    ),
    JkBmsSensorDescription(
        key="current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
        value_fn=lambda data: data.current,
    ),
    JkBmsSensorDescription(
        key="power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda data: data.power,
    ),
    JkBmsSensorDescription(
        key="charging_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda data: max(0, data.power),
    ),
    JkBmsSensorDescription(
        key="discharging_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda data: abs(data.power) if data.power < 0 else 0,
    ),
    JkBmsSensorDescription(
        key="state_of_charge",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: data.state_of_charge,
    ),
    JkBmsSensorDescription(
        key="state_of_health",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:heart-pulse",
        value_fn=lambda data: data.state_of_health,
    ),
    JkBmsSensorDescription(
        key="capacity_remaining",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        icon="mdi:battery-minus",
        suggested_display_precision=2,
        value_fn=lambda data: data.capacity_remaining,
    ),
    JkBmsSensorDescription(
        key="capacity_nominal",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        icon="mdi:battery",
        suggested_display_precision=1,
        value_fn=lambda data: data.nominal_capacity,
    ),
    JkBmsSensorDescription(
        key="cycle_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        icon="mdi:battery-sync",
        value_fn=lambda data: data.cycle_count,
    ),
    JkBmsSensorDescription(
        key="total_charging_cycle_capacity",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=lambda data: round(
            data.total_charging_cycle_capacity * data.total_voltage / 1000.0,
            2,
        ),
    ),
    JkBmsSensorDescription(
        key="total_runtime",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement="s",
        icon="mdi:timer-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.total_runtime,
    ),
    JkBmsSensorDescription(
        key="average_cell_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: data.average_cell_voltage,
    ),
    JkBmsSensorDescription(
        key="delta_cell_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        icon="mdi:battery-unknown",
        value_fn=lambda data: data.delta_cell_voltage,
    ),
    JkBmsSensorDescription(
        key="max_voltage_cell",
        icon="mdi:arrow-up-bold-box-outline",
        value_fn=lambda data: data.max_voltage_cell,
    ),
    JkBmsSensorDescription(
        key="min_voltage_cell",
        icon="mdi:arrow-down-bold-box-outline",
        value_fn=lambda data: data.min_voltage_cell,
    ),
    JkBmsSensorDescription(
        key="mosfet_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.mosfet_temperature,
    ),
    JkBmsSensorDescription(
        key="temperature_1",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_1,
    ),
    JkBmsSensorDescription(
        key="temperature_2",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_2,
    ),
    JkBmsSensorDescription(
        key="balance_current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
        icon="mdi:scale-balance",
        value_fn=lambda data: data.balance_current,
    ),
    JkBmsSensorDescription(
        key="balancer_status",
        icon="mdi:seesaw",
        value_fn=lambda data: data.balancer_status,
        dynamic=True,
    ),
    JkBmsSensorDescription(
        key="faults",
        icon="mdi:alert-circle-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: len(data.errors) or None,
        dynamic=True,
    ),
)


def _cell_voltage(index: int) -> JkBmsSensorDescription:
    return JkBmsSensorDescription(
        key=f"cell_voltage_{index + 1}",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data, i=index: (
            data.cell_voltages[i] if i < len(data.cell_voltages) else None
        ),
    )


def _cell_resistance(index: int) -> JkBmsSensorDescription:
    return JkBmsSensorDescription(
        key=f"cell_resistance_{index + 1}",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ω",
        suggested_display_precision=4,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        icon="mdi:resistor",
        value_fn=lambda data, i=index: (
            data.cell_resistances[i] if i < len(data.cell_resistances) else None
        ),
    )


CELL_SENSORS: tuple[JkBmsSensorDescription, ...] = tuple(
    description
    for index in range(MAX_CELLS)
    for description in (_cell_voltage(index), _cell_resistance(index))
)


@dataclass(frozen=True, kw_only=True)
class JkBmsSettingsSensorDescription(SensorEntityDescription):
    """Describe a sensor backed by the settings or the device info frame."""

    value_fn: Callable[[Settings | None, DeviceInfo | None], float | str | None]


SETTINGS_SENSORS: tuple[JkBmsSettingsSensorDescription, ...] = (
    JkBmsSettingsSensorDescription(
        key="nominal_capacity_settings",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        icon="mdi:battery-sync",
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: settings.nominal_capacity if settings else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_model",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.model if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="manufacturing_date",
        icon="mdi:calendar-clock",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.manufacturing_date if info else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensors of one BMS."""
    coordinator = entry.runtime_data

    @callback
    def _cell_descriptions(count: int) -> list[JkBmsSensorDescription]:
        return [
            description
            for index in range(min(count, MAX_CELLS))
            for description in (_cell_voltage(index), _cell_resistance(index))
        ]

    entities: list[SensorEntity] = [
        JkBmsSensor(coordinator, entry, description) for description in SENSOR_TYPES
    ]
    entities.extend(
        JkBmsSensor(coordinator, entry, description)
        for description in _cell_descriptions(8)
    )
    entities.extend(
        JkBmsSettingsSensor(coordinator, entry, description)
        for description in SETTINGS_SENSORS
    )
    async_add_entities(entities)

    # The cell count is only known once the settings frame arrived.
    known = [8]

    @callback
    def _add_more_cells() -> None:
        settings = coordinator.settings
        if settings is None:
            return
        cell_count = settings.cell_count or MAX_CELLS
        if cell_count <= known[0]:
            return
        new = [
            JkBmsSensor(coordinator, entry, description)
            for description in _cell_descriptions(cell_count)[known[0] * 2 :]
        ]
        known[0] = min(cell_count, MAX_CELLS)
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_switch_listener(_add_more_cells))


class JkBmsSensor(JkBmsEntity, SensorEntity):
    """A measurement of the BMS."""

    entity_description: JkBmsSensorDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | str | None:
        """Return the current value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def available(self) -> bool:
        """Return True while the BMS delivers data."""
        return self.coordinator.data_available


class JkBmsSettingsSensor(JkBmsEntity, SensorEntity):
    """A value read from the settings or the device info frame."""

    entity_description: JkBmsSettingsSensorDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsSettingsSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description
        entry.async_on_unload(
            coordinator.async_add_switch_listener(self.async_write_ha_state),
        )
        entry.async_on_unload(
            coordinator.async_add_info_listener(self.async_write_ha_state),
        )

    @property
    def native_value(self) -> float | str | None:
        """Return the current value."""
        return self.entity_description.value_fn(
            self.coordinator.settings,
            self.coordinator.device_info,
        )
