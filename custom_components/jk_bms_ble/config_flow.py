"""Config flow for the JK-BMS BLE integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from bleak.exc import BleakError
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import DOMAIN, HANDSHAKE_TIMEOUT
from .options_flow import JkBmsOptionsFlow
from .protocol import DeviceInfo
from .transport import ProbeTransport

_LOGGER = logging.getLogger(__name__)

# Names advertised by JK BMS units: "JK_B2A8S20P", "JK-B2A8S20P", ...
NAME_PREFIXES = ("jk_", "jk-")


def looks_like_jk_bms(name: str | None) -> bool:
    """Return True if an advertised name belongs to a JK BMS."""
    if not name:
        return False
    lowered = name.lower()
    return lowered.startswith(NAME_PREFIXES) and len(lowered) >= 6


class JkBmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle discovery and the manual setup."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._address: str | None = None
        self._advertised_name: str | None = None
        self._device_info: DeviceInfo | None = None
        self._probe_error: str | None = None

    # -------------------------------------------------------------- discovery ---
    async def async_step_bluetooth(
        self,
        discovery_info: BluetoothServiceInfoBleak,
    ) -> ConfigFlowResult:
        """Handle a device found by the bluetooth integration."""
        address = format_mac(discovery_info.address)
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured(updates={CONF_ADDRESS: address})
        self._address = address
        self._advertised_name = discovery_info.name
        self.context["title_placeholders"] = {
            "name": discovery_info.name or address,
            "address": address,
        }
        self._device_info = await self._async_probe()
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm the discovered device."""
        assert self._address is not None
        if user_input is not None:
            if self._device_info is None:
                self._device_info = await self._async_probe()
            if self._device_info is None:
                return self.async_show_form(
                    step_id="bluetooth_confirm",
                    description_placeholders=self._placeholders(),
                    errors={"base": self._probe_error or "cannot_connect"},
                )
            return self.async_create_entry(
                title=self._title(),
                data={CONF_ADDRESS: self._address},
            )
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders=self._placeholders(),
            errors={"base": self._probe_error} if self._probe_error else {},
        )

    # ----------------------------------------------------------------- manual ---
    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Pick a device from the bluetooth device list."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = format_mac(user_input[CONF_ADDRESS])
            await self.async_set_unique_id(address)
            self._abort_if_unique_id_configured()
            self._address = address
            self._device_info = await self._async_probe()
            if self._device_info is None:
                errors["base"] = self._probe_error or "cannot_connect"
            else:
                return self.async_create_entry(
                    title=self._title(),
                    data={CONF_ADDRESS: address},
                )

        configured = {entry.unique_id for entry in self._async_current_entries()}
        devices = [
            info
            for info in async_discovered_service_info(self.hass, connectable=True)
            if format_mac(info.address) not in configured
        ]
        if not devices:
            return self.async_abort(reason="no_devices_found")
        devices.sort(
            key=lambda info: (
                not looks_like_jk_bms(info.name),
                (info.name or "").lower(),
                info.address,
            ),
        )
        options = [
            SelectOptionDict(
                value=info.address,
                label=f"{info.name or info.address} ({format_mac(info.address)})",
            )
            for info in devices
        ]
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                            sort=False,
                        ),
                    ),
                },
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------- util ---
    def _title(self) -> str:
        info = self._device_info
        if info is not None and info.name:
            return info.name
        if info is not None and info.model:
            return info.model
        return self._advertised_name or self._address or "JK BMS"

    def _placeholders(self) -> dict[str, str]:
        info = self._device_info
        return {
            "name": self._title(),
            "address": self._address or "",
            "model": info.model if info else "",
            "hw_version": info.hardware_version if info else "",
            "sw_version": info.software_version if info else "",
            "serial_number": info.serial_number if info else "",
        }

    async def _async_probe(self) -> DeviceInfo | None:
        """Connect briefly and read the identification frame."""
        self._probe_error = None
        if self._address is None:
            self._probe_error = "cannot_connect"
            return None
        ble_device = async_ble_device_from_address(
            self.hass,
            self._address,
            connectable=True,
        )
        if ble_device is None:
            self._probe_error = "device_not_found"
            return None
        transport = ProbeTransport()
        try:
            await asyncio.wait_for(
                transport.async_probe(self.hass, ble_device, self._advertised_name),
                HANDSHAKE_TIMEOUT,
            )
        except TimeoutError:
            self._probe_error = "timeout"
        except BleakError as err:
            _LOGGER.debug("Probe of %s failed: %s", self._address, err)
            self._probe_error = "cannot_connect"
        finally:
            await transport.async_disconnect()
        return transport.device_info

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> JkBmsOptionsFlow:
        """Return the options flow."""
        return JkBmsOptionsFlow(config_entry)
