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
)

from .const import (
    CONF_INTERVAL,
    CONF_MODE,
    DEFAULT_INTERVAL,
    DEFAULT_MODE,
    MAX_INTERVAL,
    MIN_INTERVAL,
    MODE_INTERVAL,
    MODE_PERSISTENT,
)


class JkBmsOptionsFlow(OptionsFlow):
    """Configure the connection mode."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize the options flow."""
        self._entry = config_entry

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        """Show and store the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        options = self._entry.options
        return self.async_show_form(
            step_id="init",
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
                        ),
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
                        ),
                    ),
                },
            ),
        )
