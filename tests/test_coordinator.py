"""Tests for the coordinator helpers that do not need bluetooth."""

from __future__ import annotations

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
    data = CellData(errors=(4, 5, 31))
    assert data.faults == (
        "cell_overvoltage",
        "cell_undervoltage",
        "coproc_communication",
    )
    assert CellData().faults == ()


def test_switch_registers() -> None:
    """The three switch registers are unique."""
    assert len({REG_CHARGING_SWITCH, REG_DISCHARGING_SWITCH, REG_BALANCER_SWITCH}) == 3
