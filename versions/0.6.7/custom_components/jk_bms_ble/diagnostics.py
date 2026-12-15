"""Diagnostics support for the JK-BMS BLE integration."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import JkBmsConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: JkBmsConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    transport = coordinator.transport
    data = coordinator.data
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
        "device_info": (
            asdict(coordinator.device_info) if coordinator.device_info else None
        ),
        "settings": (asdict(coordinator.settings) if coordinator.settings else None),
        "cell_data": (
            {key: value for key, value in asdict(data).items() if key != "raw"}
            if data
            else None
        ),
        "last_frame": (
            transport.last_frame.hex(" ")
            if transport.last_frame
            else (data.raw.hex(" ") if data and data.raw else None)
        ),
    }
