"""Switch platform for the JK-BMS BLE integration.

Only the three documented holding registers of the JK02_32S layout are
available. Each write is confirmed by the settings frame the BMS sends back,
a rejected or ignored write raises an error instead of pretending success.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity
from .protocol import (
    REG_BALANCER_SWITCH,
    REG_CHARGING_SWITCH,
    REG_DISCHARGING_SWITCH,
)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class JkBmsSwitchDescription(SwitchEntityDescription):
    """Describe a JK BMS switch."""

    register: int


SWITCHES: tuple[JkBmsSwitchDescription, ...] = (
    # Names as in batmon-ha, so the entity ids stay the same.
    JkBmsSwitchDescription(
        key="charging_mosfet",
        translation_key="charging_mosfet",
        register=REG_CHARGING_SWITCH,
        icon="mdi:battery-charging",
    ),
    JkBmsSwitchDescription(
        key="discharging_mosfet",
        translation_key="discharging_mosfet",
        register=REG_DISCHARGING_SWITCH,
        icon="mdi:battery-arrow-down",
    ),
    JkBmsSwitchDescription(
        key="balancer",
        translation_key="balancer",
        register=REG_BALANCER_SWITCH,
        icon="mdi:seesaw",
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the switches of one BMS."""
    coordinator = entry.runtime_data
    async_add_entities(
        JkBmsSwitch(coordinator, entry, description) for description in SWITCHES
    )


class JkBmsSwitch(JkBmsEntity, SwitchEntity):
    """A holding register of the BMS."""

    entity_description: JkBmsSwitchDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsSwitchDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description
        entry.async_on_unload(
            coordinator.async_add_switch_listener(self.async_write_ha_state),
        )

    @property
    def is_on(self) -> bool | None:
        """Return the last state reported by the BMS."""
        if (
            state := self.coordinator.switch_state(self.entity_description.register)
        ) is None:
            # The settings frame has not arrived yet (interval mode): keep the
            # state Home Assistant learned so the service can be called.
            return super().is_on
        return state

    async def async_turn_on(self, **kwargs: object) -> None:
        """Enable the register."""
        await self.coordinator.async_write_switch(
            self.entity_description.register,
            enabled=True,
        )

    async def async_turn_off(self, **kwargs: object) -> None:
        """Disable the register."""
        await self.coordinator.async_write_switch(
            self.entity_description.register,
            enabled=False,
        )
