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
from datetime import UTC, datetime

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


def _active_fault_names(data: CellData) -> str | None:
    """Return the active alarm names as a readable string."""
    return ", ".join(data.faults) or None


def _device_time(data: CellData) -> datetime | None:
    """Return the clock of the BMS as an aware datetime."""
    if not data.device_time:
        return None
    return datetime.fromtimestamp(data.device_time, UTC)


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

    value_fn: Callable[[CellData], float | int | str | datetime | None]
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
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    JkBmsSensorDescription(
        key="state_of_health",
        translation_key="state_of_health",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        icon="mdi:battery-heart-variant",
        value_fn=lambda data: data.state_of_health,
        entity_category=EntityCategory.DIAGNOSTIC,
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
        entity_category=EntityCategory.DIAGNOSTIC,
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
        entity_category=EntityCategory.DIAGNOSTIC,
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
        value_fn=lambda data: max(0, data.power),
    ),
    JkBmsSensorDescription(
        key="discharging_power",
        translation_key="discharging_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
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
    JkBmsSensorDescription(
        key="fault_names",
        translation_key="fault_names",
        icon="mdi:alert-circle-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_active_fault_names,
        dynamic=True,
    ),
    JkBmsSensorDescription(
        key="temperature_3",
        translation_key="temperature_3",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_3,
    ),
    JkBmsSensorDescription(
        key="temperature_4",
        translation_key="temperature_4",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_4,
    ),
    JkBmsSensorDescription(
        key="temperature_5",
        translation_key="temperature_5",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda data: data.temperature_5,
    ),
    JkBmsSensorDescription(
        key="heating_current",
        translation_key="heating_current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
        icon="mdi:radiator",
        value_fn=lambda data: data.heating_current,
    ),
    JkBmsSensorDescription(
        key="device_time",
        translation_key="device_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_device_time,
    ),
    JkBmsSensorDescription(
        key="enabled_cells_mask",
        translation_key="enabled_cells_mask",
        icon="mdi:grid",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.enabled_cells_mask,
    ),
    JkBmsSensorDescription(
        key="temperature_sensor_presence",
        translation_key="temperature_sensor_presence",
        icon="mdi:thermometer-lines",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.temperature_sensor_presence,
    ),
    JkBmsSensorDescription(
        key="wire_resistance_warning",
        translation_key="wire_resistance_warning",
        icon="mdi:resistor",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.wire_resistance_warning,
    ),
    JkBmsSensorDescription(
        key="user_alarm",
        translation_key="user_alarm",
        icon="mdi:alert",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.user_alarm,
    ),
    JkBmsSensorDescription(
        key="user_alarm_2",
        translation_key="user_alarm_2",
        icon="mdi:alert",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.user_alarm_2,
    ),
    JkBmsSensorDescription(
        key="switch_status_mask",
        translation_key="switch_status_mask",
        icon="mdi:toggle-switch",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.switch_status_mask,
    ),
    JkBmsSensorDescription(
        key="discharge_current_correction",
        translation_key="discharge_current_correction",
        icon="mdi:tune",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.discharge_current_correction,
    ),
    JkBmsSensorDescription(
        key="charge_current_sensor_voltage",
        translation_key="charge_current_sensor_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.charge_current_sensor_voltage,
    ),
    JkBmsSensorDescription(
        key="discharge_current_sensor_voltage",
        translation_key="discharge_current_sensor_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.discharge_current_sensor_voltage,
    ),
    JkBmsSensorDescription(
        key="battery_voltage_correction",
        translation_key="battery_voltage_correction",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.battery_voltage_correction,
    ),
    JkBmsSensorDescription(
        key="battery_voltage_raw",
        translation_key="battery_voltage_raw",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.battery_voltage_raw,
    ),
    JkBmsSensorDescription(
        key="detail_log_count",
        translation_key="detail_log_count",
        icon="mdi:book-open-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.detail_log_count,
    ),
    JkBmsSensorDescription(
        key="charge_status_time",
        translation_key="charge_status_time",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.charge_status_time,
    ),
    JkBmsSensorDescription(
        key="charge_status",
        translation_key="charge_status",
        icon="mdi:battery-charging",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.charge_status,
    ),
    JkBmsSensorDescription(
        key="cell_type",
        translation_key="cell_type",
        device_class=SensorDeviceClass.ENUM,
        options=["lto", "lipo", "liion", "lifepo4", "titanate", "unknown"],
        icon="mdi:battery",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.cell_type_name,
    ),
    JkBmsSensorDescription(
        key="frame_counter",
        translation_key="frame_counter",
        icon="mdi:counter",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.frame_counter,
    ),
    JkBmsSensorDescription(
        key="smart_sleep_countdown",
        translation_key="smart_sleep_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.smart_sleep_countdown,
    ),
    JkBmsSensorDescription(
        key="emergency_time_countdown",
        translation_key="emergency_time_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.emergency_time_countdown,
    ),
    JkBmsSensorDescription(
        key="discharge_ocp_recovery_countdown",
        translation_key="discharge_ocp_recovery_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.discharge_ocp_recovery_countdown,
    ),
    JkBmsSensorDescription(
        key="discharge_scp_recovery_countdown",
        translation_key="discharge_scp_recovery_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.discharge_scp_recovery_countdown,
    ),
    JkBmsSensorDescription(
        key="charge_ocp_recovery_countdown",
        translation_key="charge_ocp_recovery_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.charge_ocp_recovery_countdown,
    ),
    JkBmsSensorDescription(
        key="charge_scp_recovery_countdown",
        translation_key="charge_scp_recovery_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.charge_scp_recovery_countdown,
    ),
    JkBmsSensorDescription(
        key="cell_uvp_recovery_countdown",
        translation_key="cell_uvp_recovery_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.cell_uvp_recovery_countdown,
    ),
    JkBmsSensorDescription(
        key="cell_ovp_recovery_countdown",
        translation_key="cell_ovp_recovery_countdown",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.cell_ovp_recovery_countdown,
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
    # True when the value comes from the identification frame only.
    from_device_info: bool = False


def _wire_resistance(index: int) -> JkBmsSettingsSensorDescription:
    """Return the diagnostic sensor of one configured wire resistance."""
    return JkBmsSettingsSensorDescription(
        key=f"wire_resistance_{index + 1}",
        translation_key=f"wire_resistance_{index + 1}",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="mΩ",
        suggested_display_precision=3,
        icon="mdi:resistor",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info, i=index: (
            settings.wire_resistances[i]
            if settings and i < len(settings.wire_resistances)
            else None
        ),
    )


SETTINGS_SENSORS: tuple[JkBmsSettingsSensorDescription, ...] = (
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
    JkBmsSettingsSensorDescription(
        key="device_name",
        translation_key="device_name",
        icon="mdi:rename-box",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.name if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_hardware_version",
        translation_key="device_hardware_version",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.hardware_version if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_software_version",
        translation_key="device_software_version",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.software_version if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_serial_number",
        translation_key="device_serial_number",
        icon="mdi:identifier",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.serial_number if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_power_on_count",
        translation_key="device_power_on_count",
        icon="mdi:power-cycle",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.power_on_count if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_user_data",
        translation_key="device_user_data",
        icon="mdi:form-text",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.user_data if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_user_data_2",
        translation_key="device_user_data_2",
        icon="mdi:form-text",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: info.user_data_2 if info else None,
    ),
    JkBmsSettingsSensorDescription(
        key="device_supported_commands",
        translation_key="device_supported_commands",
        icon="mdi:format-list-checks",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: (
            info.supported_commands_hex
            if info and info.supported_commands_reported
            else None
        ),
    ),
    JkBmsSettingsSensorDescription(
        key="device_has_clock",
        translation_key="device_has_clock",
        icon="mdi:clock-check",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: (
            ("yes" if info.has_clock else "no") if info else None
        ),
        from_device_info=True,
    ),
    JkBmsSettingsSensorDescription(
        key="device_address",
        translation_key="device_address",
        icon="mdi:identifier",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: settings.device_address if settings else None,
    ),
    JkBmsSettingsSensorDescription(
        key="settings_controls",
        translation_key="settings_controls",
        icon="mdi:tune",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: settings.controls if settings else None,
    ),
    JkBmsSettingsSensorDescription(
        key="data_field_enable_control",
        translation_key="data_field_enable_control",
        icon="mdi:tune-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda settings, info: (
            settings.data_field_enable_control if settings else None
        ),
    ),
    *(_wire_resistance(index) for index in range(32)),
)

CONNECTION_STATUS_DESCRIPTION = SensorEntityDescription(
    key="connection_status",
    translation_key="connection_status",
    device_class=SensorDeviceClass.ENUM,
    options=["online", "offline"],
    icon="mdi:bluetooth-connect",
    entity_category=EntityCategory.DIAGNOSTIC,
)

LAST_ERROR_DESCRIPTION = SensorEntityDescription(
    key="last_error",
    translation_key="last_error",
    icon="mdi:alert-circle-outline",
    entity_category=EntityCategory.DIAGNOSTIC,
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
    entities.append(
        JkBmsConnectionStatusSensor(coordinator, entry, CONNECTION_STATUS_DESCRIPTION)
    )
    entities.append(JkBmsLastErrorSensor(coordinator, entry, LAST_ERROR_DESCRIPTION))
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
    def available(self) -> bool:
        """A value of the identification frame needs no settings frame."""
        if self.entity_description.from_device_info:
            return self.coordinator.device_info is not None
        return super().available

    @property
    def native_value(self) -> float | str | None:
        """Return the current value."""
        return self.entity_description.value_fn(
            self.coordinator.settings,
            self.coordinator.device_info,
        )


class JkBmsConnectionStatusSensor(JkBmsEntity, SensorEntity):
    """Always available link state with diagnostic attributes."""

    entity_description: SensorEntityDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the connection status sensor."""
        super().__init__(coordinator, entry, description.key, description)

    @property
    def available(self) -> bool:
        """Return True even while the BMS is offline."""
        return True

    @property
    def native_value(self) -> str:
        """Return online or offline."""
        return "online" if self.coordinator.available else "offline"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Return the reason, the last data time and the grace period."""
        last_data_at = self.coordinator.last_data_at
        return {
            "last_error": self.coordinator.last_error,
            "last_data_at": (
                datetime.fromtimestamp(last_data_at, UTC).isoformat()
                if last_data_at is not None
                else None
            ),
            "offline_after": self.coordinator.offline_after,
        }


class JkBmsLastErrorSensor(JkBmsEntity, SensorEntity):
    """Always available text sensor with the last connection error."""

    entity_description: SensorEntityDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the last error sensor."""
        super().__init__(coordinator, entry, description.key, description)

    @property
    def available(self) -> bool:
        """Return True even while the BMS is offline."""
        return True

    @property
    def native_value(self) -> str | None:
        """Return the last error or None while the link is healthy."""
        return self.coordinator.last_error
