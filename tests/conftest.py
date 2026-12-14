"""Test configuration for the JK BMS (BLE) integration."""

from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

pytest_plugins = ["pytest_homeassistant_custom_component"]


@pytest.fixture(autouse=True)
def auto_enable_sockets(socket_enabled):
    """Allow sockets: the bluetooth setup talks to the D-Bus socket."""
    yield


FRAMES = pathlib.Path(__file__).parent / "frames"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components for every test."""
    yield


@pytest.fixture
def expected_lingering_timers() -> bool:
    """Lingering timer checks are not relevant for these tests."""
    return True


@pytest.fixture
def expected_lingering_tasks() -> bool:
    """Lingering task checks are not relevant for these tests."""
    return True


@pytest.fixture(scope="session")
def cell_data_frame() -> bytes:
    """Return a real 300 byte cell data frame."""
    return bytes.fromhex((FRAMES / "cell_data.hex").read_text().strip())


@pytest.fixture(scope="session")
def settings_frame() -> bytes:
    """Return a real 300 byte settings frame."""
    return bytes.fromhex((FRAMES / "settings.hex").read_text().strip())
