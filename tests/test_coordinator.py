"""Tests for the coordinator helpers that do not need bluetooth."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

from custom_components.jk_bms_ble import bt, protocol, transport
from custom_components.jk_bms_ble.const import (
    CONF_OFFLINE_AFTER,
    MAX_CONNECT_ATTEMPTS,
    MODE_INTERVAL,
    MODE_PERSISTENT,
)
from custom_components.jk_bms_ble.coordinator import JkBmsCoordinator
from custom_components.jk_bms_ble.protocol import (
    REG_BALANCER_SWITCH,
    REG_CHARGING_SWITCH,
    REG_DISCHARGING_SWITCH,
    CellData,
)


def _cell(current: float, power: float) -> CellData:
    return CellData(current=current, power=power)


def test_charging_and_discharging_flags() -> None:
    """The flags follow the sign of the current."""
    assert _cell(5.0, 250.0).charging is True
    assert _cell(5.0, 250.0).discharging is False
    assert _cell(-5.0, -250.0).discharging is True
    assert _cell(-5.0, -250.0).charging is False
    assert _cell(0.0, 0.0).charging is False
    assert _cell(0.0, 0.0).discharging is False


def test_fault_names() -> None:
    """Alarm bits are translated into readable names."""
    data = CellData(errors=(4, 5, 6))
    assert data.faults == (
        "cell_overvoltage",
        "battery_overvoltage",
        "charge_overcurrent",
    )
    assert CellData().faults == ()


def test_switch_registers() -> None:
    """The three switch registers are unique."""
    assert len({REG_CHARGING_SWITCH, REG_DISCHARGING_SWITCH, REG_BALANCER_SWITCH}) == 3


def test_settings_password_from_frame() -> None:
    """The device info frame carries the settings password (app side only)."""
    frame = bytearray(300)
    frame[0:4] = protocol.FRAME_HEADER
    frame[4] = protocol.FRAME_DEVICE_INFO
    frame[118:134] = b"12345678".ljust(16, b"\x00")
    frame[299] = protocol.checksum(frame[:299])
    info = protocol.decode_device_info(bytes(frame))
    assert info.settings_password == "12345678"
    assert "12345678" not in repr(info)
    assert protocol.decode_settings_password(bytes(frame)) == "12345678"
    assert protocol.normalize_password("") is None
    assert protocol.normalize_password("abc") is None
    assert protocol.normalize_password(" 123456 ") == "123456"


def test_offline_grace_period() -> None:
    """Persistent links wait the configured time, interval mode two polls."""
    coordinator = object.__new__(JkBmsCoordinator)
    coordinator.config_entry = type("Entry", (), {"options": {}})()

    assert coordinator._offline_seconds(MODE_PERSISTENT, 60) == 300
    assert coordinator._offline_seconds(MODE_INTERVAL, 60) == 300
    assert coordinator._offline_seconds(MODE_INTERVAL, 600) == 1245

    coordinator.config_entry = type(
        "Entry", (), {"options": {CONF_OFFLINE_AFTER: 30}}
    )()
    assert coordinator._offline_seconds(MODE_PERSISTENT, 60) == 1800


def test_local_adapter_label() -> None:
    """The local adapter is called Bluetooth, even when listed with its MAC."""
    assert bt.is_local_source("hci0")
    assert bt.is_local_source("hci0_adapter")
    assert bt.is_local_source("a8:a0:92:de:cd:66_adapter")
    assert not bt.is_local_source("30:c9:22:ef:1e:e2")
    # Home Assistant 2026.12 reports the MAC of the radio as source.
    assert bt.is_local_source("A8:A0:92:DE:CD:66", ["hci0", "A8:A0:92:DE:CD:66"])
    assert bt.adapter_label("A8:A0:92:DE:CD:66", ["hci0", "A8:A0:92:DE:CD:66"]) == (
        "Bluetooth"
    )
    assert bt.adapter_label("hci0") == "Bluetooth"
    assert bt.adapter_label("a8:a0:92:de:cd:66_adapter") == "Bluetooth"
    assert (
        bt.adapter_label("30:c9:22:ef:1e:e2") == "Bluetooth-Proxy (30:c9:22:ef:1e:e2)"
    )


def test_address_spellings_cover_upper_and_lower_case() -> None:
    """Lookups must work with the upper case addresses of HA 2026.12."""
    assert bt.address_spellings("c8:47:80:2a:3b:51") == [
        "c8:47:80:2a:3b:51",
        "C8:47:80:2A:3B:51",
    ]
    assert bt.address_spellings("C8:47:80:2A:3B:51") == [
        "C8:47:80:2A:3B:51",
        "c8:47:80:2a:3b:51",
    ]



async def _no_sleep(_delay: float) -> None:
    """Skip the backoff between the attempts."""


def _some_device() -> object:
    """Return any advertisement, the transport fails anyway."""
    return object()


async def test_link_loop_gives_up_after_five_attempts(hass) -> None:
    """Every attempt makes the BMS beep: after five the loop stays quiet."""
    attempts = 0

    class _Transport:
        async def async_connect(self, *args, **kwargs):
            nonlocal attempts
            attempts += 1
            raise OSError("unreachable")

        async def async_disconnect(self):
            return None

    entry = MagicMock()
    entry.options = {}
    entry.data = {}
    with patch.object(JkBmsCoordinator, "__init__", lambda self, *a, **k: None):
        coordinator = JkBmsCoordinator.__new__(JkBmsCoordinator)
    coordinator.address = "c8:47:80:2a:3b:51"
    coordinator.device_name = "411122C1369"
    coordinator.adapter = None
    coordinator._transport = _Transport()
    coordinator._stop = asyncio.Event()
    coordinator._connect_failures = 0
    coordinator.connect_count = 0
    coordinator.last_error = None
    coordinator._available = True
    coordinator._offline_timer = None
    coordinator._offline_after = 300
    coordinator._async_ble_device = _some_device
    coordinator._async_sleep = _no_sleep
    coordinator.async_update_listeners = lambda: None

    await asyncio.wait_for(coordinator._async_link_loop(), 5)
    assert attempts == MAX_CONNECT_ATTEMPTS
    assert "reload" in coordinator.last_error
    assert coordinator._available is False


async def test_silent_link_is_not_retried(hass) -> None:
    """A link without data made the BMS beep for nothing: no second try."""
    connects = 0

    class _Transport:
        frames = 0

        async def async_connect(self, *args, **kwargs):
            nonlocal connects
            connects += 1

        async def async_disconnect(self):
            return None

    with patch.object(JkBmsCoordinator, "__init__", lambda self, *a, **k: None):
        coordinator = JkBmsCoordinator.__new__(JkBmsCoordinator)
    coordinator.address = "c8:47:80:2a:3b:51"
    coordinator.device_name = "411122C1369"
    coordinator.adapter = None
    coordinator._transport = _Transport()
    coordinator._stop = asyncio.Event()
    coordinator._connect_failures = 0
    coordinator.connect_count = 0
    coordinator._available = True
    coordinator._offline_timer = None
    coordinator._offline_after = 300
    coordinator.last_error = None
    coordinator._async_ble_device = _some_device
    coordinator._async_sleep = _no_sleep
    coordinator.async_update_listeners = lambda: None

    async def _serve() -> None:
        return None

    coordinator._async_serve_connection = _serve
    await asyncio.wait_for(coordinator._async_link_loop(), 5)
    assert connects == 1
    assert coordinator._available is False
    assert "no data" in coordinator.last_error


def test_transport_has_no_hidden_retries() -> None:
    """Every connection makes the BMS beep, the coordinator counts them."""
    assert transport.CONNECT_ATTEMPTS == 1
    assert transport.CONNECT_MAX_ATTEMPTS == 1
