"""Entity tiers: which entity is part of the default view.

Every entity of the integration belongs to exactly one tier:

``core``
    Always part of the default view (the values a battery user needs:
    voltage, cells, power, state of charge, the three MOSFET switches, ...).

``groups``
    Hidden in the default mode, shown in the expert mode. Each entity of a
    group can be shown in the default mode by selecting that group in the
    setup/options dialog.

``statics``
    Always hidden (raw frames, correction values, masks, counters): they are
    only enabled by the user himself.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

TIER_CORE: Final = "core"
TIER_GROUPS: Final = "groups"
TIER_STATICS: Final = "statics"

MODE_DEFAULT: Final = "default"
MODE_EXPERT: Final = "expert"

# Sections of the dialogs (the order is the order in the UI).
SECTION_POWER: Final = "power"
SECTION_STATUS: Final = "status"
SECTION_ANALYSIS: Final = "analysis"
SECTION_CONFIG: Final = "config"

SECTIONS: Final = (SECTION_POWER, SECTION_STATUS, SECTION_ANALYSIS, SECTION_CONFIG)

GROUP_BATTERY_CELLS = "battery_cells"
GROUP_TEMPERATURES = "temperatures"
GROUP_CURRENT_CAPACITY = "current_capacity"
GROUP_CELL_RESISTANCE = "cell_resistance"
GROUP_WIRE_RESISTANCE = "wire_resistance"
GROUP_ENERGY_THROUGHPUT = "energy_throughput"
GROUP_DEVICE_INFO = "device_info"
GROUP_CONNECTION = "connection_diagnostics"
GROUP_STATUS_DETAILS = "status_details"
GROUP_RAW_VALUES = "raw_values"
GROUP_COUNTERS = "counters"
GROUP_MASKS = "flags_and_masks"
GROUP_CONTROLS = "protection_controls"
GROUP_SWITCHES = "switching_controls"


@dataclass(frozen=True, slots=True)
class EntityGroup:
    """A selectable group of entities."""

    key: str
    section: str


GROUP_ORDER: Final = (
    EntityGroup(GROUP_BATTERY_CELLS, SECTION_POWER),
    EntityGroup(GROUP_TEMPERATURES, SECTION_POWER),
    EntityGroup(GROUP_CURRENT_CAPACITY, SECTION_POWER),
    EntityGroup(GROUP_CELL_RESISTANCE, SECTION_ANALYSIS),
    EntityGroup(GROUP_WIRE_RESISTANCE, SECTION_ANALYSIS),
    EntityGroup(GROUP_ENERGY_THROUGHPUT, SECTION_ANALYSIS),
    EntityGroup(GROUP_DEVICE_INFO, SECTION_ANALYSIS),
    EntityGroup(GROUP_CONNECTION, SECTION_STATUS),
    EntityGroup(GROUP_STATUS_DETAILS, SECTION_STATUS),
    EntityGroup(GROUP_MASKS, SECTION_STATUS),
    EntityGroup(GROUP_RAW_VALUES, SECTION_ANALYSIS),
    EntityGroup(GROUP_COUNTERS, SECTION_ANALYSIS),
    EntityGroup(GROUP_CONTROLS, SECTION_CONFIG),
    EntityGroup(GROUP_SWITCHES, SECTION_CONFIG),
)

ALL_GROUPS: Final = tuple(item.key for item in GROUP_ORDER)
GROUP_SECTIONS: Final = {item.key: item.section for item in GROUP_ORDER}

# Sensor keys.
_CORE_SENSORS: Final = (
    "nominal_capacity",
    "aged_capacity",
    "total_voltage",
    "current",
    "power",
    "charging_power",
    "discharging_power",
    "state_of_charge",
    "state_of_health",
    "capacity_remaining",
    "cycle_count",
    "mosfet_temperature",
    "temperature_1",
    "temperature_2",
    "balancer_status",
    "total_runtime",
    "average_cell_voltage",
    "delta_cell_voltage",
    "cell_voltage_min",
    "cell_voltage_max",
    "cell_voltage_median",
    "energy_charged",
    "energy_discharged",
    "device_model",
    "device_name",
)

# Marker for a key that is always hidden (the expert mode shows no raw values).
_STATIC: Final = "__static__"

_GROUPED_SENSORS: Final = {
    "balance_current": GROUP_CURRENT_CAPACITY,
    "heating_current": GROUP_CURRENT_CAPACITY,
    "capacity_nominal": GROUP_CURRENT_CAPACITY,
    "temperature_3": GROUP_TEMPERATURES,
    "temperature_4": GROUP_TEMPERATURES,
    "temperature_5": GROUP_TEMPERATURES,
    "total_charging_cycle_capacity": GROUP_ENERGY_THROUGHPUT,
    "min_voltage_cell": GROUP_CELL_RESISTANCE,
    "max_voltage_cell": GROUP_CELL_RESISTANCE,
    "device_power_on_count": GROUP_DEVICE_INFO,
    "device_hardware_version": GROUP_DEVICE_INFO,
    "device_software_version": GROUP_DEVICE_INFO,
    "manufacturing_date": GROUP_DEVICE_INFO,
    "device_serial_number": GROUP_DEVICE_INFO,
    "device_supported_commands": GROUP_DEVICE_INFO,
    "cell_type": GROUP_DEVICE_INFO,
    "charge_current_sensor_voltage": GROUP_DEVICE_INFO,
    "discharge_current_sensor_voltage": GROUP_DEVICE_INFO,
    "faults": GROUP_STATUS_DETAILS,
    "fault_names": GROUP_STATUS_DETAILS,
    "charge_status": GROUP_STATUS_DETAILS,
    "charge_status_time": GROUP_STATUS_DETAILS,
    "connection_status": GROUP_CONNECTION,
    "last_error": GROUP_CONNECTION,
    "link_connects": GROUP_CONNECTION,
    "device_time": GROUP_CONNECTION,
    # Shown in the expert mode.
    "emergency_time_countdown": GROUP_COUNTERS,
    # Only ever shown when the user enables the entity by hand.
    "link_age": _STATIC,
    "num_samples": _STATIC,
    "detail_log_count": _STATIC,
    "battery_voltage_raw": _STATIC,
    "battery_voltage_correction": _STATIC,
    "discharge_current_correction": _STATIC,
    "user_alarm": _STATIC,
    "user_alarm_2": _STATIC,
    "device_user_data": _STATIC,
    "device_user_data_2": _STATIC,
    "device_address": _STATIC,
    "device_has_clock": _STATIC,
    "frame_counter": _STATIC,
    "smart_sleep_countdown": _STATIC,
    "charge_ocp_recovery_countdown": _STATIC,
    "charge_scp_recovery_countdown": _STATIC,
    "discharge_ocp_recovery_countdown": _STATIC,
    "discharge_scp_recovery_countdown": _STATIC,
    "cell_uvp_recovery_countdown": _STATIC,
    "cell_ovp_recovery_countdown": _STATIC,
    "enabled_cells_mask": _STATIC,
    "temperature_sensor_presence": _STATIC,
    "wire_resistance_warning": _STATIC,
    "switch_status_mask": _STATIC,
    "data_field_enable_control": _STATIC,
    "settings_controls": _STATIC,
}

# Keys with a trailing number: prefix -> (group, core up to this index). A
# missing group means "always hidden" beyond the core range.
_NUMBERED_SENSORS: Final = {
    "cell_voltage": (GROUP_BATTERY_CELLS, 8),
    "cell_resistance": (GROUP_CELL_RESISTANCE, 0),
    "wire_resistance": (None, 0),
}

_CORE_BINARY_SENSORS: Final = ("charging", "discharging", "balancing", "fault")
_GROUPED_BINARY_SENSORS: Final = {
    "charging_mosfet": GROUP_CONNECTION,
    "discharging_mosfet": GROUP_CONNECTION,
    "charger_plugged": GROUP_CONNECTION,
    "heater": GROUP_CONNECTION,
    "precharging": GROUP_STATUS_DETAILS,
    "pcl_module": GROUP_STATUS_DETAILS,
}

_CORE_SWITCHES: Final = ("charging_mosfet", "discharging_mosfet", "balancer")


@dataclass(frozen=True, slots=True)
class EntityTier:
    """The tier of one entity and - for groups - its group."""

    tier: str
    group: str | None = None


def sensor_tier(key: str) -> EntityTier:
    """Return the tier of a sensor key (cell/wire sensors included)."""
    group = _GROUPED_SENSORS.get(key)
    prefix, _, suffix = key.rpartition("_")
    numbered = _NUMBERED_SENSORS.get(prefix) if suffix.isdigit() else None
    if numbered is not None:
        group, core_upto = numbered
        index = int(suffix)
        if index <= core_upto:
            return EntityTier(TIER_CORE)
        # Wire and cell resistances above the last real cell are raw values.
        if group is None:
            return EntityTier(TIER_STATICS)
    if group == _STATIC:
        return EntityTier(TIER_STATICS)
    if group is not None:
        return EntityTier(TIER_GROUPS, group)
    if key in _CORE_SENSORS:
        return EntityTier(TIER_CORE)
    return EntityTier(TIER_STATICS)


def binary_sensor_tier(key: str) -> EntityTier:
    """Return the tier of a binary sensor key."""
    if key in _CORE_BINARY_SENSORS:
        return EntityTier(TIER_CORE)
    return EntityTier(
        TIER_GROUPS, _GROUPED_BINARY_SENSORS.get(key, GROUP_STATUS_DETAILS)
    )


def switch_tier(key: str) -> EntityTier:
    """Return the tier of a switch key."""
    if key in _CORE_SWITCHES:
        return EntityTier(TIER_CORE)
    return EntityTier(TIER_GROUPS, GROUP_SWITCHES)


def setting_tier(_key: str) -> EntityTier:
    """Return the tier of a number or select setting."""
    return EntityTier(TIER_GROUPS, GROUP_CONTROLS)


def entity_tier(platform: str, key: str) -> EntityTier:
    """Return the tier of an entity of the given platform."""
    if platform == "sensor":
        return sensor_tier(key)
    if platform == "binary_sensor":
        return binary_sensor_tier(key)
    if platform == "switch":
        return switch_tier(key)
    # Number, select and button belong to the configuration.
    return setting_tier(key)


def is_visible(tier: EntityTier, mode: str, groups: Iterable[str]) -> bool:
    """Return True when an entity belongs to the selected view."""
    if tier.tier == TIER_CORE:
        return True
    if tier.tier == TIER_STATICS:
        return False
    if mode == MODE_EXPERT:
        return True
    return tier.group in set(groups)


def groups_for_section(section: str) -> tuple[str, ...]:
    """Return the group keys of one section."""
    return tuple(item.key for item in GROUP_ORDER if item.section == section)
