"""Shared base entity for the JK-BMS BLE integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import JkBmsConfigEntry, JkBmsCoordinator


class JkBmsEntity(CoordinatorEntity[JkBmsCoordinator]):
    """Base entity of a JK BMS."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}-{key}"

    @property
    def available(self) -> bool:
        """Return True while the BMS delivers fresh data."""
        return self.coordinator.available

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device information."""
        coordinator = self.coordinator
        info = coordinator.device_info
        return DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={("bluetooth", coordinator.address)},
            # The device is named after its serial number only; Home Assistant
            # lets the user rename it (no fixed name, so the registry name is
            # used). batmon called the device "<serial> (<pack>)".
            name=None,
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
