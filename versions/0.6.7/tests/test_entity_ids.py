"""The entity ids must follow the names, not the device class."""

from __future__ import annotations

import json
import pathlib

from homeassistant.helpers.entity import UNDEFINED

from custom_components.jk_bms_ble import binary_sensor, sensor, switch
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
    for platform, descriptions in (
        ("sensor", [item.key for item in sensor.SENSOR_TYPES]),
        ("switch", [item.key for item in switch.SWITCHES]),
        ("binary_sensor", [item.key for item in binary_sensor.BINARY_SENSORS]),
    ):
        named = _names(platform)
        for key in descriptions:
            assert key in named, f"{platform}.{key} has no name"


def test_descriptions_use_translation_keys() -> None:
    """Every description names itself by its translation key."""
    for item in sensor.SENSOR_TYPES + switch.SWITCHES + binary_sensor.BINARY_SENSORS:
        assert item.translation_key == item.key
        assert item.name is UNDEFINED


def test_link_and_settings_sensors_have_a_base_name() -> None:
    """Sensors outside SENSOR_TYPES need the name for their entity id too."""
    for description in sensor.LINK_SENSORS + sensor.SETTINGS_SENSORS:
        assert jk_entity.OBJECT_ID_BASES.get(description.key), description.key
