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
        self._object_id_key = key
        if description is not None:
            self.entity_description = description

    @property
    def suggested_object_id(self) -> str | None:
        """Return the language independent base of the entity id.

        Home Assistant derives the entity id from the localized name unless
        the entity suggests one. The stored English name keeps the entity id
        English on every language (the display name stays translated).
        """
        return OBJECT_ID_BASES.get(self._object_id_key)

    @property
    def available(self) -> bool:
        """Return True while the BMS delivers fresh data."""
        return self.coordinator.available

    @property
    def force_update(self) -> bool:
        """Write the state on every publish while frames are bundled.

        Without it Home Assistant keeps the old timestamp when the value did
        not change, so a quiet BMS looks stale although it is polled.
        """
        return self.coordinator.publish_interval > 0

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device information."""
        coordinator = self.coordinator
        info = coordinator.device_info
        # The name of the entry (serial number unless the user named the BMS).
        name = coordinator.device_name
        if not name and info is not None:
            name = info.serial_number
        return DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={("bluetooth", coordinator.address)},
            # The device follows the entry title; the registry never renames a
            # device the user named himself (name_by_user wins there).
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
