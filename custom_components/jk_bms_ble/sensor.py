"""Sensor platform for the JK-BMS BLE integration.

The entity names follow the batmon-ha integration (``Voltage``, ``Soc``,
``Cell Volt 1``, ...). Batteries that ran on batmon keep their entity ids when
the device is called ``<serial> (<pack>)`` and the pack name matches, so
dashboards, automations and long term statistics keep working.
"""

from __future__ import annotations

import logging
import statistics
import time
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


def _aged_capacity(data: CellData) -> float | None:
    """Return the effective pack capacity, derived like batmon does it."""
    if data.nominal_capacity > 0 and data.state_of_health > 0:
        return round(data.nominal_capacity * data.state_of_health / 100.0, 2)
    return None


def _median(values: tuple[float, ...]) -> float | None:
    return round(statistics.median(values), 3) if values else None


ENERGY_SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="energy_charged",
        translation_key="energy_charged",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        icon="mdi:battery-charging",
    ),
    SensorEntityDescription(
        key="energy_discharged",
        translation_key="energy_discharged",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        icon="mdi:battery-arrow-down",
    ),
)


@dataclass(frozen=True, kw_only=True)
class JkBmsSensorDescription(SensorEntityDescription):
    """Describe a JK BMS sensor."""

    value_fn: Callable[[CellData], float | int | str | None]
    dynamic: bool = False


# Names as in batmon-ha (bmslib/wire/fields.py, bmslib/mqtt_util.py), so that
# entity ids, automations and statistics of a former batmon setup stay valid.
SENSOR_TYPES: tuple[JkBmsSensorDescription, ...] = (
    JkBmsSensorDescription(
        key="total_voltage",
        translation_key="total_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        icon="mdi:meter-electric",
        value_fn=lambda data: data.total_voltage,
    ),
    JkBmsSensorDescription(
        key="current",
        translation_key="current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
        value_fn=lambda data: data.current,
    ),
    JkBmsSensorDescription(
        key="balance_current",
        translation_key="balance_current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
        icon="mdi:scale-unbalanced",
        value_fn=lambda data: data.balance_current,
    ),
    JkBmsSensorDescription(
        key="state_of_charge",
        translation_key="state_of_charge",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:battery",
        value_fn=lambda data: data.state_of_charge,
    ),
    JkBmsSensorDescription(
        key="power",
        translation_key="power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        icon="mdi:flash",
        value_fn=lambda data: data.power,
    ),
    JkBmsSensorDescription(
        key="nominal_capacity",
        translation_key="nominal_capacity",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        suggested_display_precision=2,
        icon="mdi:car-battery",
        value_fn=lambda data: data.nominal_capacity,
    ),
    JkBmsSensorDescription(
        key="aged_capacity",
        translation_key="aged_capacity",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        suggested_display_precision=2,
        icon="mdi:battery-heart-variant",
        value_fn=_aged_capacity,
    ),
    JkBmsSensorDescription(
        key="state_of_health",
        translation_key="state_of_health",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        icon="mdi:battery-heart-variant",
        value_fn=lambda data: data.state_of_health,
    ),
    JkBmsSensorDescription(
        key="total_charging_cycle_capacity",
        translation_key="total_charging_cycle_capacity",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement="Ah",
        suggested_display_precision=2,
        icon="mdi:battery-sync",
        value_fn=lambda data: data.total_charging_cycle_capacity,
    ),
    JkBmsSensorDescription(
        key="cycle_count",
        translation_key="cycle_count",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:battery-sync",
        value_fn=lambda data: data.cycle_count,
    ),
    JkBmsSensorDescription(
        key="capacity_remaining",
        translation_key="capacity_remaining",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        suggested_display_precision=2,
        icon="mdi:battery-minus",
        value_fn=lambda data: data.capacity_remaining,
    ),
    JkBmsSensorDescription(
        key="mosfet_temperature",
        translation_key="mosfet_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        icon="mdi:thermometer",
        value_fn=lambda data: data.mosfet_temperature,
    ),
    JkBmsSensorDescription(
        key="temperature_1",
        translation_key="temperature_1",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_1,
    ),
    JkBmsSensorDescription(
        key="temperature_2",
        translation_key="temperature_2",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_2,
    ),
    JkBmsSensorDescription(
        key="total_runtime",
        translation_key="total_runtime",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        icon="mdi:clock",
        value_fn=lambda data: data.total_runtime,
    ),
    JkBmsSensorDescription(
        key="cell_voltage_min",
        translation_key="cell_voltage_min",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: min(data.cell_voltages) if data.cell_voltages else None,
    ),
    JkBmsSensorDescription(
        key="cell_voltage_max",
        translation_key="cell_voltage_max",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: max(data.cell_voltages) if data.cell_voltages else None,
    ),
    JkBmsSensorDescription(
        key="average_cell_voltage",
        translation_key="average_cell_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: data.average_cell_voltage,
    ),
    JkBmsSensorDescription(
        key="cell_voltage_median",
        translation_key="cell_voltage_median",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: _median(data.cell_voltages),
    ),
    JkBmsSensorDescription(
        key="delta_cell_voltage",
        translation_key="delta_cell_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        value_fn=lambda data: data.delta_cell_voltage,
    ),
    JkBmsSensorDescription(
        key="min_voltage_cell",
        translation_key="min_voltage_cell",
        icon="mdi:arrow-down-bold-box-outline",
        value_fn=lambda data: data.min_voltage_cell,
    ),
    JkBmsSensorDescription(
        key="max_voltage_cell",
        translation_key="max_voltage_cell",
        icon="mdi:arrow-up-bold-box-outline",
        value_fn=lambda data: data.max_voltage_cell,
    ),
    JkBmsSensorDescription(
        key="charging_power",
        translation_key="charging_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
        value_fn=lambda data: max(0, data.power),
    ),
    JkBmsSensorDescription(
        key="discharging_power",
        translation_key="discharging_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
        value_fn=lambda data: abs(data.power) if data.power < 0 else 0,
    ),
    JkBmsSensorDescription(
        key="balancer_status",
        translation_key="balancer_status",
        icon="mdi:seesaw",
        value_fn=lambda data: data.balancer_status,
        dynamic=True,
    ),
    JkBmsSensorDescription(
        key="faults",
        translation_key="faults",
        icon="mdi:alert-circle-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: len(data.errors) or None,
        dynamic=True,
    ),
)


def _cell_voltage(index: int) -> JkBmsSensorDescription:
    return JkBmsSensorDescription(
        key=f"cell_voltage_{index + 1}",
        translation_key=f"cell_voltage_{index + 1}",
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
        translation_key=f"cell_resistance_{index + 1}",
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


def _link_connects(coordinator: JkBmsCoordinator) -> int:
    """Return how often the integration connected to the BMS since start."""
    return coordinator.connect_count


def _link_age(coordinator: JkBmsCoordinator) -> int | None:
    """Return the age of the link in seconds (batmon: Link age)."""
    if coordinator.last_data_at is None:
        return None
    return int(time.time() - coordinator.last_data_at)


def _num_samples(coordinator: JkBmsCoordinator) -> int:
    """Return the number of frames received since start."""
    return coordinator.frame_count


LINK_SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="link_connects",
        translation_key="link_connects",
        state_class=SensorStateClass.TOTAL_INCREASING,
        icon="mdi:connection",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="link_age",
        translation_key="link_age",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="num_samples",
        translation_key="num_samples",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:counter",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


@dataclass(frozen=True, kw_only=True)
class JkBmsSettingsSensorDescription(SensorEntityDescription):
    """Describe a sensor backed by the settings or the device info frame."""

    value_fn: Callable[[Settings | None, DeviceInfo | None], float | str | None]


SETTINGS_SENSORS: tuple[JkBmsSettingsSensorDescription, ...] = (
    JkBmsSettingsSensorDescription(
        key="nominal_capacity_settings",
        translation_key="nominal_capacity_settings",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="Ah",
        icon="mdi:battery-sync",
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: settings.nominal_capacity if settings else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_model",
        translation_key="device_model",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.model if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="manufacturing_date",
        translation_key="manufacturing_date",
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
        JkBmsEnergySensor(coordinator, entry, description)
        for description in ENERGY_SENSORS
    )
    entities.extend(
        JkBmsLinkSensor(coordinator, entry, description) for description in LINK_SENSORS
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
        super().__init__(coordinator, entry, description.key, description)

    @property
    def native_value(self) -> float | int | str | None:
        """Return the current value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)


class JkBmsEnergySensor(JkBmsEntity, SensorEntity):
    """An energy counter integrated from the power of the frames."""

    entity_description: SensorEntityDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the energy sensor."""
        super().__init__(coordinator, entry, description.key, description)

    @property
    def native_value(self) -> float:
        """Return the counter in kWh."""
        if self.entity_description.key == "energy_charged":
            return round(self.coordinator.energy_charged, 3)
        return round(self.coordinator.energy_discharged, 3)


class JkBmsLinkSensor(JkBmsEntity, SensorEntity):
    """A value about the bluetooth link, not about the battery."""

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the link sensor."""
        super().__init__(coordinator, entry, description.key, description)

    @property
    def native_value(self) -> float | int | None:
        """Return the current value."""
        if self.entity_description.key == "link_age":
            return _link_age(self.coordinator)
        if self.entity_description.key == "num_samples":
            return _num_samples(self.coordinator)
        return _link_connects(self.coordinator)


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
        super().__init__(coordinator, entry, description.key, description)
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
