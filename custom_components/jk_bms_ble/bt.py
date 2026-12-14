"""Bluetooth helpers of the JK-BMS BLE integration."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Iterable
from typing import Any

from bleak.backends.device import BLEDevice
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    async_ble_device_from_address,
    async_register_callback,
    async_scanner_devices_by_address,
)
from homeassistant.core import callback as hass_callback

_LOGGER = logging.getLogger(__name__)

ADAPTER_SOURCE_SUFFIX = "_adapter"
_HCI = re.compile(r"hci\d+")

# Home Assistant reports bluetooth addresses in upper case since 2026.12,
# older releases and the config entry use lower case. Every lookup therefore
# tries both spellings.
MATCH_TIMEOUT = 30.0


def address_spellings(address: str) -> list[str]:
    """Return the spellings of an address that the bluetooth stack uses."""
    spellings = [address, address.upper(), address.lower()]
    return list(dict.fromkeys(value for value in spellings if value))


def async_ble_device(
    hass: Any, address: str, source: str | None = None
) -> BLEDevice | None:
    """Return the BLEDevice of an address, preferably via a certain scanner.

    ``async_scanner_devices_by_address`` does not evaluate the scanner
    preferences, so the connection path via the chosen adapter is kept.
    """
    for spelling in address_spellings(address):
        if source:
            for found in async_scanner_devices_by_address(
                hass, spelling, connectable=True
            ):
                if str(found.scanner.source).upper() == source.upper():
                    return found.ble_device
        if ble_device := async_ble_device_from_address(
            hass, spelling, connectable=True
        ):
            return ble_device
    if source:
        _LOGGER.debug("No advertisement via %s, using any adapter", source)
    return None


def async_scanner_sources(hass: Any, address: str) -> list[str]:
    """Return the scanners (adapter or proxy) that heard the address."""
    sources: list[str] = []
    for spelling in address_spellings(address):
        for found in async_scanner_devices_by_address(hass, spelling, connectable=True):
            source = str(found.scanner.source)
            if source not in sources:
                sources.append(source)
    return sources


def is_local_source(source: str, adapters: Iterable[str] = ()) -> bool:
    """Return True for the source of a bluetooth adapter of this host.

    Home Assistant 2026.12 uses the MAC of the radio as scanner source
    (``A8:A0:92:DE:CD:66``), older releases ``hci0`` / ``hci0_adapter`` and
    some builds ``a8:a0:92:de:cd:66_adapter``. ``adapters`` holds both: the
    names of the adapters (``hci0``) and the MACs of their radios.
    """
    if _HCI.fullmatch(source):
        return True
    if source.endswith(ADAPTER_SOURCE_SUFFIX):
        return True
    if not source:
        return False
    wanted = {value.upper() for value in adapters}
    return source.upper() in wanted


def adapter_label(source: str, adapters: Iterable[str] = ()) -> str:
    """Label a scanner source as local adapter or proxy."""
    if is_local_source(source, adapters):
        return "Bluetooth"
    return f"Bluetooth-Proxy ({source})"


def async_register_address_callback(
    hass: Any,
    on_advertisement: Callable[[Any, Any], None],
    address: str,
    mode: BluetoothScanningMode = BluetoothScanningMode.ACTIVE,
) -> Callable[[], None]:
    """Scan for an address, whatever case the bluetooth stack uses.

    Without an active scan the latest advertisement of a sleepy device ages
    out, so the callback keeps the stack scanning while it is registered.
    """
    cancels = [
        async_register_callback(
            hass,
            on_advertisement,
            {"address": spelling},
            mode,
        )
        for spelling in address_spellings(address)
    ]

    @hass_callback
    def cancel() -> None:
        for cancel_callback in cancels:
            cancel_callback()

    return cancel


def _address_of(service_info: Any) -> str:
    address = getattr(service_info, "address", "")
    return str(address).upper()


async def async_wait_for_addresses(
    hass: Any,
    addresses: Iterable[str],
    timeout: float = MATCH_TIMEOUT,
) -> str | None:
    """Hold an active scan until one of the addresses is heard.

    Returns the first address that was seen, or ``None`` after the timeout.
    """
    wanted = {value.upper() for value in addresses}
    if not wanted:
        return None
    found: asyncio.Future[str] = hass.loop.create_future()

    def _async_seen(service_info: Any, _change: Any) -> None:
        address = _address_of(service_info)
        if address in wanted and not found.done():
            found.set_result(address)

    cancel = async_register_address_callback(
        hass, _async_seen, next(iter(wanted)), BluetoothScanningMode.ACTIVE
    )
    try:
        async with asyncio.timeout(timeout):
            return await found
    except TimeoutError:
        return None
    finally:
        cancel()
