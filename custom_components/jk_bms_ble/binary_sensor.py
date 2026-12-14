"""Binary sensors of the JK-BMS BLE integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity
from .protocol import CellData

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class JkBmsBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a JK BMS binary sensor."""

    value_fn: Callable[[CellData], bool]


BINARY_SENSORS: tuple[JkBmsBinarySensorDescription, ...] = (
    # Names as in batmon-ha, so the entity ids stay the same.
    JkBmsBinarySensorDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=lambda data: data.charging,
    ),
    JkBmsBinarySensorDescription(
        key="discharging",
        translation_key="discharging",
        device_class=BinarySensorDeviceClass.POWER,
        icon="mdi:battery-arrow-down",
        value_fn=lambda data: data.discharging,
    ),
    JkBmsBinarySensorDescription(
        key="balancing",
        translation_key="balancing",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:scale-balance",
        value_fn=lambda data: data.balancing,
    ),
    JkBmsBinarySensorDescription(
        key="charging_mosfet",
        translation_key="charging_mosfet",
        device_class=BinarySensorDeviceClass.POWER,
        icon="mdi:switch",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.charging_mosfet,
    ),
    JkBmsBinarySensorDescription(
        key="discharging_mosfet",
        translation_key="discharging_mosfet",
        device_class=BinarySensorDeviceClass.POWER,
        icon="mdi:switch",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.discharging_mosfet,
    ),
    JkBmsBinarySensorDescription(
        key="fault",
        translation_key="fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda data: bool(data.errors),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the binary sensors of one BMS."""
    coordinator = entry.runtime_data
    async_add_entities(
        JkBmsBinarySensor(coordinator, entry, description)
        for description in BINARY_SENSORS
    )


class JkBmsBinarySensor(JkBmsEntity, BinarySensorEntity):
    """A boolean state of the BMS."""

    entity_description: JkBmsBinarySensorDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the current state."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)
