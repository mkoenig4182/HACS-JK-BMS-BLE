"""Options flow for the JK-BMS BLE integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, OptionsFlow
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_ENTITY_ENABLED,
    CONF_ENTITY_GROUPS,
    CONF_ENTITY_HIDDEN,
    CONF_ENTITY_MODE,
    CONF_INTERVAL,
    CONF_MARK_OFFLINE,
    CONF_MODE,
    CONF_NAME,
    CONF_OFFLINE_AFTER,
    CONF_PASSWORD,
    CONF_UPDATE_INTERVAL,
    DEFAULT_INTERVAL,
    DEFAULT_MARK_OFFLINE,
    DEFAULT_MODE,
    DEFAULT_OFFLINE_AFTER,
    DEFAULT_UPDATE_INTERVAL,
    MAX_INTERVAL,
    MAX_OFFLINE_AFTER,
    MAX_UPDATE_INTERVAL,
    MIN_INTERVAL,
    MIN_OFFLINE_AFTER,
    MIN_UPDATE_INTERVAL,
    MODE_INTERVAL,
    MODE_PERSISTENT,
)
from .naming import async_store_name
from .tiers import (
    ALL_GROUPS,
    SECTION_ANALYSIS,
    SECTION_CONFIG,
    SECTION_POWER,
    SECTION_STATUS,
    groups_for_section,
)
from .view import entry_groups, entry_mode
from .view_flow import group_selector, selected_groups, submitted_mode, view_selector

SECTIONS = (SECTION_POWER, SECTION_STATUS, SECTION_ANALYSIS, SECTION_CONFIG)


class JkBmsOptionsFlow(OptionsFlow):
    """Configure the connection, the name and the shown entities."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize the options flow."""
        self._entry = config_entry
        self._entry_name = config_entry.title

    def _current(self) -> dict[str, Any]:
        """Return the view stored in the entry (or the migration default)."""
        return {
            CONF_ENTITY_MODE: entry_mode(self._entry),
            CONF_ENTITY_GROUPS: list(entry_groups(self._entry)),
        }

    async def _async_save(self, mode: str, groups: list[str]) -> None:
        """Store the view in the entry.

        A changed view starts without the manual choices of old entities: the
        user picked the view, so it decides again. Only an entity that was
        enabled by hand and is still hidden by the new view keeps its choice.
        """
        data = dict(self._entry.data)
        data[CONF_ENTITY_MODE] = mode
        data[CONF_ENTITY_GROUPS] = [
            group for group in ALL_GROUPS if group in set(groups)
        ]
        if data.get(CONF_ENTITY_HIDDEN) is not None:
            data[CONF_ENTITY_HIDDEN] = []
        if data.get(CONF_ENTITY_ENABLED) is not None:
            data[CONF_ENTITY_ENABLED] = []
        if data != dict(self._entry.data):
            self.hass.config_entries.async_update_entry(self._entry, data=data)

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        """Show and store the options."""
        errors: dict[str, str] = {}
        password = self._entry.options.get(CONF_PASSWORD, "")
        if user_input is not None:
            current = self._current()
            if (mode := submitted_mode(user_input)) is not None:
                current[CONF_ENTITY_MODE] = mode
            current[CONF_ENTITY_GROUPS] = selected_groups(
                user_input, SECTIONS, current=current[CONF_ENTITY_GROUPS]
            )
            # The view never travels in the options: it belongs to the entry.
            user_input.pop(CONF_ENTITY_MODE, None)
            for section in SECTIONS:
                user_input.pop(f"groups_{section}", None)
            raw = str(user_input.get(CONF_PASSWORD) or "").strip()
            if raw and not raw.isdigit():
                errors[CONF_PASSWORD] = "invalid_password"
            else:
                name = str(user_input.pop(CONF_NAME, "") or "").strip()
                # The name lives in the entry: the update listener renames the
                # entities, the options only carry the connection settings.
                self._entry_name = name
                await self._async_save(
                    current[CONF_ENTITY_MODE], current[CONF_ENTITY_GROUPS]
                )
                result = self.async_create_entry(title="", data=user_input)
                if name:
                    async_store_name(self.hass, self._entry.entry_id, name)
                return result
            password = raw
        options = self._entry.options
        view = self._current()
        schema: dict[Any, Any] = {
            vol.Optional(CONF_NAME, default=self._entry.title): TextSelector(),
            vol.Required(
                CONF_MODE,
                default=options.get(CONF_MODE, DEFAULT_MODE),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(
                            value=MODE_PERSISTENT,
                            label=(
                                "Permanent connection (live data, blocks the JK app)"
                            ),
                        ),
                        SelectOptionDict(
                            value=MODE_INTERVAL,
                            label=("Connect at an interval (JK app stays usable)"),
                        ),
                    ],
                    mode="list",
                    translation_key=CONF_MODE,
                )
            ),
            vol.Required(
                CONF_INTERVAL,
                default=options.get(CONF_INTERVAL, DEFAULT_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_INTERVAL,
                    max=MAX_INTERVAL,
                    step=5,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_UPDATE_INTERVAL,
                default=options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_UPDATE_INTERVAL,
                    max=MAX_UPDATE_INTERVAL,
                    step=5,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MARK_OFFLINE,
                default=options.get(CONF_MARK_OFFLINE, DEFAULT_MARK_OFFLINE),
            ): BooleanSelector(),
            vol.Required(
                CONF_OFFLINE_AFTER,
                default=options.get(CONF_OFFLINE_AFTER, DEFAULT_OFFLINE_AFTER),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_OFFLINE_AFTER,
                    max=MAX_OFFLINE_AFTER,
                    step=1,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(CONF_PASSWORD, default=password): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
        }
        schema[vol.Required(CONF_ENTITY_MODE, default=view[CONF_ENTITY_MODE])] = (
            view_selector()
        )
        for section in SECTIONS:
            allowed = groups_for_section(section)
            schema[
                vol.Optional(
                    f"groups_{section}",
                    default=[
                        group for group in view[CONF_ENTITY_GROUPS] if group in allowed
                    ],
                )
            ] = group_selector(section)
        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(schema),
        )
