"""Tests for the bluetooth helpers (address case and adapter labels)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from bleak.backends.device import BLEDevice

from custom_components.jk_bms_ble import bt

ADDRESS = "c8:47:80:2a:3b:51"
UPPER = "C8:47:80:2A:3B:51"


def test_ble_device_falls_back_to_upper_case() -> None:
    """The device is found although the stack stores the address upper case."""

    def _lookup(_hass, address, connectable=True):
        return BLEDevice(UPPER, "411122C1369", None) if address == UPPER else None

    with patch.object(bt, "async_ble_device_from_address", side_effect=_lookup):
        device = bt.async_ble_device(MagicMock(), ADDRESS)
    assert device is not None
    assert device.address == UPPER


def test_ble_device_prefers_the_chosen_scanner() -> None:
    """A scanner source delivers the device before the general lookup."""
    found = MagicMock()
    found.scanner.source = "A8:A0:92:DE:CD:66"
    found.ble_device = BLEDevice(UPPER, "411122C1369", None)
    with (
        patch.object(bt, "async_scanner_devices_by_address", return_value=[found]),
        patch.object(bt, "async_ble_device_from_address", return_value=None) as lookup,
    ):
        device = bt.async_ble_device(MagicMock(), ADDRESS, "A8:A0:92:DE:CD:66")
    assert device is found.ble_device
    lookup.assert_not_called()


def test_register_address_callback_uses_both_spellings() -> None:
    """Both spellings are registered, the returned cancel stops both."""
    cancels: list[MagicMock] = []

    def _register(_hass, _callback, matcher, _mode):
        cancel = MagicMock()
        cancels.append(cancel)
        assert matcher["address"] in (ADDRESS, UPPER)
        return cancel

    with patch.object(bt, "async_register_callback", side_effect=_register):
        cancel = bt.async_register_address_callback(MagicMock(), MagicMock(), ADDRESS)
    assert len(cancels) == 2
    cancel()
    assert all(item.called for item in cancels)


async def test_wait_for_addresses_returns_the_spelling_of_the_stack(
    hass,
) -> None:
    """The active scan reports the address the stack uses."""
    seen = []

    def _register(_hass, callback, matcher, _mode):
        seen.append(matcher["address"])
        callback(
            type("Info", (), {"address": UPPER})(),
            None,
        )
        return MagicMock()

    with patch.object(bt, "async_register_callback", side_effect=_register):
        result = await bt.async_wait_for_addresses(hass, [ADDRESS], timeout=1)
    assert result == UPPER
    assert seen == [ADDRESS, UPPER] or sorted(seen) == sorted([ADDRESS, UPPER])


async def test_wait_for_addresses_times_out(hass) -> None:
    """No advertisement means no result after the timeout."""
    with patch.object(bt, "async_register_callback", return_value=MagicMock()):
        assert await bt.async_wait_for_addresses(hass, [ADDRESS], timeout=0.1) is None


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("A8:A0:92:DE:CD:66", True),
        ("a8:a0:92:de:cd:66", True),
        ("hci1", True),
        ("30:C9:22:EF:1E:E2", False),
        ("", False),
    ],
)
def test_local_source_detection(source: str, expected: bool) -> None:
    """The radio MAC counts as local when the adapter entry reports it."""
    adapters = ["hci0", "A8:A0:92:DE:CD:66"]
    assert bt.is_local_source(source, adapters) is expected
