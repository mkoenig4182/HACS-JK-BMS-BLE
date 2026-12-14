"""Bluetooth helpers of the JK-BMS BLE integration."""

from __future__ import annotations

import logging
from typing import Any

from bleak.backends.device import BLEDevice
from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_scanner_devices_by_address,
)

_LOGGER = logging.getLogger(__name__)


def async_ble_device(
    hass: Any, address: str, source: str | None = None
) -> BLEDevice | None:
    """Return the BLEDevice of an address, preferably via a certain scanner.

    ``async_scanner_devices_by_address`` does not evaluate the scanner
    preferences, so the connection path via the chosen adapter is kept.
    """
    if source:
        for found in async_scanner_devices_by_address(hass, address, connectable=True):
            if found.scanner.source == source:
                return found.ble_device
        _LOGGER.debug("No advertisement via %s, using any adapter", source)
    return async_ble_device_from_address(hass, address, connectable=True)
