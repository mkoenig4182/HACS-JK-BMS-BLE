"""Options flow for the JK-BMS BLE integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, OptionsFlow
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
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
    CONF_MODE,
    CONF_PASSWORD,
    DEFAULT_INTERVAL,
    DEFAULT_MODE,
    MAX_INTERVAL,
    MIN_INTERVAL,
    MODE_INTERVAL,
    MODE_PERSISTENT,
)


class JkBmsOptionsFlow(OptionsFlow):
    """Configure the connection mode, the interval and the settings password."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize the options flow."""
        self._entry = config_entry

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
                return self.async_create_entry(title="", data=user_input)
            password = raw
        options = self._entry.options
        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema(
                {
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
                    vol.Optional(CONF_PASSWORD, default=password): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
        )
