"""Select platform for writable JK-BMS settings."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity
from .protocol import SELECT_SETTINGS, SettingDefinition

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class JkBmsSelectDescription(SelectEntityDescription):
    """Describe a writable select setting."""

    definition: SettingDefinition


SELECT_TYPES: tuple[JkBmsSelectDescription, ...] = tuple(
    JkBmsSelectDescription(
        key=definition.key,
        translation_key=definition.key,
        options=list(definition.options),
        entity_category=EntityCategory.CONFIG,
        icon="mdi:select",
        definition=definition,
    )
    for definition in SELECT_SETTINGS
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the select settings of one BMS."""
    coordinator = entry.runtime_data
    async_add_entities(
        JkBmsSelect(coordinator, entry, description) for description in SELECT_TYPES
    )


class JkBmsSelect(JkBmsEntity, SelectEntity):
    """A writable select setting confirmed by readback."""

    entity_description: JkBmsSelectDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsSelectDescription,
    ) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, entry, description.key, description)
        entry.async_on_unload(
            coordinator.async_add_switch_listener(self.async_write_ha_state),
        )

    @property
    def current_option(self) -> str | None:
        """Return the option reported by the BMS."""
        value = self.coordinator.setting_value(self.entity_description.definition)
        return value if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        """Write the option and wait for the settings frame to confirm it."""
        await self.coordinator.async_write_setting(
            self.entity_description.definition, option
        )
