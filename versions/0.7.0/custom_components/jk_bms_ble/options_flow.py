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


class JkBmsOptionsFlow(OptionsFlow):
    """Configure the connection mode, the interval and the settings password."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize the options flow."""
        self._entry = config_entry
        self._entry_name = config_entry.title

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        """Show and store the options."""
        errors: dict[str, str] = {}
        password = self._entry.options.get(CONF_PASSWORD, "")
        if user_input is not None:
            raw = str(user_input.get(CONF_PASSWORD) or "").strip()
            if raw and not raw.isdigit():
                errors[CONF_PASSWORD] = "invalid_password"
            else:
                name = str(user_input.pop(CONF_NAME, "") or "").strip()
                # The name lives in the entry: the update listener renames the
                # entities, the options only carry the connection settings.
                self._entry_name = name
                result = self.async_create_entry(title="", data=user_input)
                if name:
                    async_store_name(self.hass, self._entry.entry_id, name)
                return result
            password = raw
        options = self._entry.options
        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(
                {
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
                                        "Permanent connection "
                                        "(live data, blocks the JK app)"
                                    ),
                                ),
                                SelectOptionDict(
                                    value=MODE_INTERVAL,
                                    label=(
                                        "Connect at an interval (JK app stays usable)"
                                    ),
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
                        default=options.get(
                            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                        ),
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
            ),
        )
