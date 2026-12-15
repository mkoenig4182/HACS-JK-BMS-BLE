"""Diagnostics support for the JK-BMS BLE integration."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import JkBmsConfigEntry

REDACTED: str = "**REDACTED**"


def _redact_frame(frame: bytes | None) -> str | None:
    """Return a frame as hex with the settings password bytes removed."""
    if not frame:
        return None
    if len(frame) >= 134 and frame[4] == 0x03:
        cleaned = bytearray(frame)
        cleaned[118:134] = b"\x00" * 16
        cleaned[-1] = sum(cleaned[:-1]) & 0xFF
        frame = bytes(cleaned)
    return frame.hex(" ")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    transport = coordinator.transport
    data = coordinator.data
    info = asdict(coordinator.device_info) if coordinator.device_info else None
    if info is not None:
        info["settings_password"] = REDACTED
    raw_last = transport.last_frame or (data.raw if data and data.raw else None)
    last_frame = _redact_frame(raw_last)
    return {
        "address": coordinator.address,
        "name": coordinator.device_name,
        "mode": "persistent" if coordinator.persistent else "interval",
        "connected": transport.connected,
        "available": coordinator.available,
        "data_available": coordinator.data_available,
        "offline_after": coordinator.offline_after,
        "last_data_at": (
            datetime.fromtimestamp(coordinator.last_data_at, tz=UTC).isoformat()
            if coordinator.last_data_at
            else None
        ),
        "last_error": coordinator.last_error,
        "frames": transport.frames,
        "checksum_errors": transport.checksum_errors,
        "device_info": info,
        "settings": (
            {
                key: value
                for key, value in asdict(coordinator.settings).items()
                if key != "raw"
            }
            if coordinator.settings
            else None
        ),
        "cell_data": (
            {key: value for key, value in asdict(data).items() if key != "raw"}
            if data
            else None
        ),
        "last_frame": last_frame,
    }
