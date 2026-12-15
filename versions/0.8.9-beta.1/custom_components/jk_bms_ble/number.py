"""Number platform for writable JK-BMS settings."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity
from .protocol import NUMBER_SETTINGS, SettingDefinition

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class JkBmsNumberDescription(NumberEntityDescription):
    """Describe a writable numeric setting."""

    definition: SettingDefinition


NUMBER_TYPES: tuple[JkBmsNumberDescription, ...] = tuple(
    JkBmsNumberDescription(
        key=definition.key,
        translation_key=definition.key,
        native_min_value=definition.minimum if definition.minimum is not None else 0,
        native_max_value=(
            definition.maximum if definition.maximum is not None else 1_000_000
        ),
        native_step=definition.step if definition.step is not None else 1,
        native_unit_of_measurement=definition.unit,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        icon="mdi:tune",
        definition=definition,
    )
    for definition in NUMBER_SETTINGS
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the numeric settings of one BMS."""
    coordinator = entry.runtime_data
    async_add_entities(
        JkBmsNumber(coordinator, entry, description) for description in NUMBER_TYPES
    )


class JkBmsNumber(JkBmsEntity, NumberEntity):
    """A writable numeric setting confirmed by readback."""

    entity_description: JkBmsNumberDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: JkBmsNumberDescription,
    ) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, entry, description.key, description)
        entry.async_on_unload(
            coordinator.async_add_switch_listener(self.async_write_ha_state),
        )

    @property
    def native_value(self) -> float | None:
        """Return the value from the last settings frame."""
        value = self.coordinator.setting_value(self.entity_description.definition)
        return float(value) if isinstance(value, (int, float)) else None

    async def async_set_native_value(self, value: float) -> None:
        """Write the value and wait for the settings frame to confirm it."""
        try:
            await self.coordinator.async_write_setting(
                self.entity_description.definition, value
            )
        except HomeAssistantError:
            raise
        except Exception as err:  # pragma: no cover - defensive boundary
            raise HomeAssistantError(str(err)) from err
