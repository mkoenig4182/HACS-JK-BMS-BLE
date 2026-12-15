"""Switch platform for the JK-BMS BLE integration.

Every switch is a writable setting of the JK02_32S layout. Each write is
confirmed by an acknowledgement and the settings frame the BMS sends back; a
rejected or ignored write raises an error instead of pretending success.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity
from .protocol import SWITCH_SETTINGS, SettingDefinition

PARALLEL_UPDATES = 1

_SWITCH_ICONS = {
    "charging_mosfet": "mdi:battery-charging",
    "discharging_mosfet": "mdi:battery-arrow-down",
    "balancer": "mdi:seesaw",
    "heating_switch": "mdi:radiator",
    "display_always_on": "mdi:monitor",
    "smart_sleep": "mdi:sleep",
    "special_charger": "mdi:ev-station",
    "gps_heartbeat": "mdi:crosshairs-gps",
}
_DEFAULT_ICON = "mdi:toggle-switch"


@dataclass(frozen=True, kw_only=True)
class JkBmsSwitchDescription(SwitchEntityDescription):
    """Describe a JK BMS switch."""

    register: int
    definition: SettingDefinition


SWITCHES: tuple[JkBmsSwitchDescription, ...] = tuple(
    JkBmsSwitchDescription(
        key=definition.key,
        translation_key=definition.key,
        register=definition.register,
        definition=definition,
        icon=_SWITCH_ICONS.get(definition.key, _DEFAULT_ICON),
        entity_category=EntityCategory.CONFIG,
    )
    for definition in SWITCH_SETTINGS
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
    """A writable boolean setting of the BMS."""

    entity_description: JkBmsSwitchDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsSwitchDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, entry, description.key, description)
        entry.async_on_unload(
            coordinator.async_add_switch_listener(self.async_write_ha_state),
        )

    @property
    def is_on(self) -> bool | None:
        """Return the last state reported by the BMS."""
        value = self.coordinator.setting_value(self.entity_description.definition)
        if value is None:
            # The settings frame has not arrived yet (interval mode): keep the
            # state Home Assistant learned so the service can be called.
            return super().is_on
        return bool(value)

    async def async_turn_on(self, **kwargs: object) -> None:
        """Enable the setting."""
        await self.coordinator.async_write_setting(
            self.entity_description.definition,
            True,
        )

    async def async_turn_off(self, **kwargs: object) -> None:
        """Disable the setting."""
        await self.coordinator.async_write_setting(
            self.entity_description.definition,
            False,
        )
