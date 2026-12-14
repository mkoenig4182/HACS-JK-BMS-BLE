"""Shared base entity for the JK-BMS BLE integration."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import JkBmsConfigEntry, JkBmsCoordinator


def _read_object_id_bases() -> dict[str, str]:
    """Return the stored name of every entity, independent of the language.

    Home Assistant derives the entity id from the localised name unless the
    integration supplies one, so a German install would produce
    ``sensor...._spannung``. The English strings file is the stable source.
    """
    path = pathlib.Path(__file__).with_name("strings.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # pragma: no cover - broken install
        return {}
    bases: dict[str, str] = {}
    for platform in data.get("entity", {}).values():
        for key, value in platform.items():
            if isinstance(value, dict) and (name := value.get("name")):
                bases.setdefault(key, name)
    return bases


# Read once at import time: the entities are created inside the event loop, a
# file read there is a blocking call.
OBJECT_ID_BASES: dict[str, str] = _read_object_id_bases()


class JkBmsEntity(CoordinatorEntity[JkBmsCoordinator]):
    """Base entity of a JK BMS."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        key: str,
        description: Any = None,
    ) -> None:
        """Initialize the entity.

        ``description`` is needed for the object id: subclasses assign their
        ``entity_description`` after this constructor ran.
        """
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}-{key}"
        if description is not None:
            self.entity_description = description
        # The entity id is built from this name (with the device name in
        # front). Derived from the stored translation, so it does not depend on
        # the language and never falls back to a device class name.
        base = OBJECT_ID_BASES.get(key)
        if base:
            self._attr_object_id_base = base

    @property
    def available(self) -> bool:
        """Return True while the BMS delivers fresh data."""
        return self.coordinator.available

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device information."""
        coordinator = self.coordinator
        info = coordinator.device_info
        name = (
            info.serial_number
            if info is not None and info.serial_number
            else coordinator.device_name
        )
        return DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={("bluetooth", coordinator.address)},
            # The device is named after its serial number (the entry title is
            # the serial as well). A name given by the user takes precedence.
            name=name,
            manufacturer=MANUFACTURER,
            model=info.model if info and info.model else None,
            hw_version=info.hardware_version
            if info and info.hardware_version
            else None,
            sw_version=info.software_version
            if info and info.software_version
            else None,
            serial_number=(info.serial_number if info and info.serial_number else None),
        )
