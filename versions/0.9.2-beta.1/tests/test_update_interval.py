"""The update interval keeps the recorder quiet while the link stays open."""

from __future__ import annotations

import asyncio
import pathlib
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from test_integration import FakeTransport, _device_info_frame, _setup

from custom_components.jk_bms_ble.const import (
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
)
from custom_components.jk_bms_ble.entity import JkBmsEntity


@pytest.fixture
def transport(cell_data_frame: bytes, settings_frame: bytes) -> FakeTransport:
    """Return the fake transport with the captured frames."""
    return FakeTransport(
        cell_data_frame, settings_frame, _device_info_frame(cell_data_frame)
    )


class _Counter:
    """Count how often the coordinator hands data over to the entities."""

    def __init__(self, coordinator) -> None:
        """Wrap the real method of the coordinator."""
        self.calls = 0
        self._real = coordinator.async_set_updated_data
        coordinator.async_set_updated_data = self._wrap

    def _wrap(self, data) -> None:
        self.calls += 1
        self._real(data)


async def test_update_interval_throttles_the_frames(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """A configured interval publishes at most one frame per period."""
    entry = await _setup(hass, transport, {CONF_UPDATE_INTERVAL: 60})
    coordinator = entry.runtime_data
    counter = _Counter(coordinator)
    data = coordinator.data
    coordinator._last_publish = hass.loop.time()
    coordinator._handle_cell_data(data)
    coordinator._handle_cell_data(data)
    coordinator._handle_cell_data(data)
    assert counter.calls == 0
    # The period is over: the next frame goes out.
    coordinator._last_publish -= 61
    coordinator._handle_cell_data(data)
    assert counter.calls == 1
    # The frames still arrive, they are only not published.
    assert coordinator.frame_count >= 4


async def test_update_interval_zero_publishes_every_frame(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """The default (0) keeps the live behaviour."""
    entry = await _setup(hass, transport)
    coordinator = entry.runtime_data
    assert DEFAULT_UPDATE_INTERVAL == 0
    counter = _Counter(coordinator)
    data = coordinator.data
    coordinator._handle_cell_data(data)
    coordinator._handle_cell_data(data)
    assert counter.calls == 2


async def test_update_interval_delivers_the_newest_frame(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """The last frame of a period is the one the entities see."""
    entry = await _setup(hass, transport, {CONF_UPDATE_INTERVAL: 0.05})
    coordinator = entry.runtime_data
    counter = _Counter(coordinator)
    coordinator._last_publish = hass.loop.time()
    data = coordinator.data
    coordinator._handle_cell_data(data)
    coordinator._handle_cell_data(data)
    assert counter.calls == 0
    await asyncio.sleep(0.12)
    await hass.async_block_till_done()
    assert counter.calls == 1
    assert coordinator.data is data


async def test_options_flow_stores_the_update_interval(
    hass: HomeAssistant, transport: FakeTransport
) -> None:
    """The options dialog carries the new value."""
    entry = await _setup(hass, transport)
    with patch(
        "custom_components.jk_bms_ble.coordinator.JkBmsTransport",
        return_value=transport,
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_UPDATE_INTERVAL: 120}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    stored = hass.config_entries.async_entries(DOMAIN)[0].options
    assert stored[CONF_UPDATE_INTERVAL] == 120


def test_force_update_follows_the_interval() -> None:
    """A bundled frame refreshes the timestamp, the live mode does not."""
    prop = JkBmsEntity.force_update.fget
    assert (
        prop(SimpleNamespace(coordinator=SimpleNamespace(publish_interval=0))) is False
    )
    assert (
        prop(SimpleNamespace(coordinator=SimpleNamespace(publish_interval=60))) is True
    )


def test_translations_have_no_html_tags() -> None:
    """Placeholders are escaped: a raw <name> breaks the dialog (UNCLOSED_TAG)."""
    base = pathlib.Path(__file__).parent.parent / "custom_components" / "jk_bms_ble"
    for name in ("strings.json", "translations/de.json", "translations/en.json"):
        text = (base / name).read_text(encoding="utf-8")
        assert "<" not in text.replace("&lt;", ""), name
        assert "&lt;name&gt;" in text, name
