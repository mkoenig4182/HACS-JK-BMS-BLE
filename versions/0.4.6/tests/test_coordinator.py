"""Tests for the coordinator helpers that do not need bluetooth."""

from __future__ import annotations

from custom_components.jk_bms_ble import bt, protocol
from custom_components.jk_bms_ble.const import (
    CONF_OFFLINE_AFTER,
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
