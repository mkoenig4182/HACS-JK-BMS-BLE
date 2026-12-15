"""Button platform for one-shot actions on the JK-BMS."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JkBmsConfigEntry, JkBmsCoordinator
from .entity import JkBmsEntity

PARALLEL_UPDATES = 1

BUTTONS: tuple[ButtonEntityDescription, ...] = (
    ButtonEntityDescription(
        key="sync_clock",
        translation_key="sync_clock",
        icon="mdi:clock-check",
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the buttons of one BMS.

    The identification frame (which tells whether the BMS has a clock) often
    arrives after the platforms: the button is then added as soon as it is
    known instead of waiting for the next restart.
    """
    coordinator = entry.runtime_data
    added = False

    @callback
    def _async_add_if_supported() -> None:
        nonlocal added
        info = coordinator.device_info
        if added or not info or not info.has_clock:
            return
        added = True
        async_add_entities(
            JkBmsSyncClockButton(coordinator, entry, description)
            for description in BUTTONS
        )

    _async_add_if_supported()
    entry.async_on_unload(coordinator.async_add_info_listener(_async_add_if_supported))


class JkBmsSyncClockButton(JkBmsEntity, ButtonEntity):
    """Set the clock of the BMS to the time of Home Assistant."""

    entity_description: ButtonEntityDescription

    def __init__(
        self,
        coordinator: JkBmsCoordinator,
        entry: JkBmsConfigEntry,
        description: ButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, entry, description.key, description)

    async def async_press(self, **kwargs: object) -> None:
        """Write the current time of Home Assistant to the BMS."""
        await self.coordinator.async_sync_clock(self.coordinator.hass_time())
