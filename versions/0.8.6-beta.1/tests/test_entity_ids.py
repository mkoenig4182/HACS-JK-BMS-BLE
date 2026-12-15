"""The entity ids must follow the names, not the device class."""

from __future__ import annotations

import json
import pathlib

from homeassistant.const import EntityCategory
from homeassistant.helpers.entity import UNDEFINED

from custom_components.jk_bms_ble import (
    binary_sensor,
    number,
    select,
    sensor,
    switch,
)
from custom_components.jk_bms_ble import entity as jk_entity

TRANSLATIONS = pathlib.Path("custom_components/jk_bms_ble/translations/de.json")


def _names(platform: str) -> dict[str, str]:
    data = json.loads(TRANSLATIONS.read_text())
    return {
        key: value["name"]
        for key, value in data["entity"][platform].items()
        if "name" in value
    }


def test_every_description_has_a_translated_name() -> None:
    """A description without translation falls back to the device class name.

    Home Assistant derives the entity id from that name, so a German battery
    would end up with ``sensor...._spannung_4`` instead of ``cell_volt_1``.
    """
    en_path = pathlib.Path("custom_components/jk_bms_ble/translations/en.json")
    en_entity = json.loads(en_path.read_text())["entity"]
    for platform, descriptions in (
        (
            "sensor",
            [item.key for item in sensor.SENSOR_TYPES]
            + [item.key for item in sensor.LINK_SENSORS]
            + [item.key for item in sensor.SETTINGS_SENSORS]
            + [item.key for item in sensor.ENERGY_SENSORS]
            + [sensor.CONNECTION_STATUS_DESCRIPTION.key]
            + [sensor.LAST_ERROR_DESCRIPTION.key]
            + [
                f"cell_{kind}_{index}"
                for index in range(1, 33)
                for kind in ("voltage", "resistance")
            ],
        ),
        ("switch", [item.key for item in switch.SWITCHES]),
        ("binary_sensor", [item.key for item in binary_sensor.BINARY_SENSORS]),
        ("number", [item.key for item in number.NUMBER_TYPES]),
        ("select", [item.key for item in select.SELECT_TYPES]),
    ):
        named = _names(platform)
        for key in descriptions:
            assert key in named, f"{platform}.{key} has no name in de"
            assert key in en_entity[platform], f"{platform}.{key} has no name in en"
            assert (
                key
                in json.loads(
                    pathlib.Path(
                        "custom_components/jk_bms_ble/strings.json"
                    ).read_text()
                )["entity"][platform]
            ), f"{platform}.{key} has no name in strings"


def test_descriptions_use_translation_keys() -> None:
    """Every description names itself by its translation key."""
    for item in (
        sensor.SENSOR_TYPES
        + switch.SWITCHES
        + binary_sensor.BINARY_SENSORS
        + number.NUMBER_TYPES
        + select.SELECT_TYPES
    ):
        assert item.translation_key == item.key
        assert item.name is UNDEFINED


def test_link_and_settings_sensors_have_a_base_name() -> None:
    """Sensors outside SENSOR_TYPES need the name for their entity id too."""
    for description in (
        sensor.LINK_SENSORS
        + sensor.SETTINGS_SENSORS
        + sensor.ENERGY_SENSORS
        + (sensor.CONNECTION_STATUS_DESCRIPTION, sensor.LAST_ERROR_DESCRIPTION)
    ):
        assert jk_entity.OBJECT_ID_BASES.get(description.key), description.key


def test_entity_categories_follow_the_requirements() -> None:
    """Writable settings are config, diagnostics are diagnostic, values normal."""
    for item in (
        list(switch.SWITCHES) + list(number.NUMBER_TYPES) + list(select.SELECT_TYPES)
    ):
        assert item.entity_category is EntityCategory.CONFIG, item.key
    for item in (
        list(sensor.SETTINGS_SENSORS)
        + list(sensor.LINK_SENSORS)
        + [sensor.CONNECTION_STATUS_DESCRIPTION, sensor.LAST_ERROR_DESCRIPTION]
        + [
            description
            for description in sensor.SENSOR_TYPES
            if description.key
            in {
                "faults",
                "fault_names",
                "device_time",
                "enabled_cells_mask",
                "temperature_sensor_presence",
                "wire_resistance_warning",
                "user_alarm",
                "user_alarm_2",
                "switch_status_mask",
                "discharge_current_correction",
                "charge_current_sensor_voltage",
                "discharge_current_sensor_voltage",
                "battery_voltage_correction",
                "battery_voltage_raw",
                "detail_log_count",
                "charge_status_time",
                "charge_status",
                "cell_type",
                "frame_counter",
                "smart_sleep_countdown",
                "emergency_time_countdown",
                "discharge_ocp_recovery_countdown",
                "discharge_scp_recovery_countdown",
                "charge_ocp_recovery_countdown",
                "charge_scp_recovery_countdown",
                "cell_uvp_recovery_countdown",
                "cell_ovp_recovery_countdown",
            }
        ]
    ):
        assert item.entity_category is EntityCategory.DIAGNOSTIC, item.key
    for key in ("total_voltage", "current", "power", "charging_power", "temperature_1"):
        item = next(
            description for description in sensor.SENSOR_TYPES if description.key == key
        )
        assert item.entity_category is None, key


def test_no_duplicate_keys_per_platform() -> None:
    """Each platform exposes every key at most once."""
    for platform, items in (
        ("sensor", list(sensor.SENSOR_TYPES) + list(sensor.SETTINGS_SENSORS)),
        ("binary_sensor", list(binary_sensor.BINARY_SENSORS)),
        ("switch", list(switch.SWITCHES)),
        ("number", list(number.NUMBER_TYPES)),
        ("select", list(select.SELECT_TYPES)),
    ):
        keys = [item.key for item in items]
        assert len(keys) == len(set(keys)), platform
