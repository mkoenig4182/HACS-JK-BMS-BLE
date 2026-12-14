"""Tests for the config flow of the JK BMS (BLE) integration."""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import patch

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from homeassistant import config_entries
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.jk_bms_ble.config_flow import looks_like_jk_bms
from custom_components.jk_bms_ble.const import DOMAIN
from custom_components.jk_bms_ble.protocol import DeviceInfo
from custom_components.jk_bms_ble.transport import ProbeTransport

ADDRESS = "c8:47:80:2a:3b:51"
DISPLAY_ADDRESS = "C8:47:80:2A:3B:51"
SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
DEVICE_INFO = DeviceInfo(
    model="JK_B2A8S20P",
    hardware_version="11.XA",
    software_version="11.48",
    name="JK_B2A8S20P",
    manufacturing_date="230915",
    serial_number="SN0001",
)


def build_service_info(address: str = ADDRESS, name: str = "JK_B2A8S20P"):
    """Build a bluetooth advertisement of a JK BMS."""
    advertisement = AdvertisementData(
        local_name=name,
        manufacturer_data={},
        service_data={},
        service_uuids=[SERVICE_UUID],
        tx_power=-40,
        rssi=-60,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak(
        name,
        address,
        -60,
        {},
        {},
        [SERVICE_UUID],
        "local",
        BLEDevice(address, name, None),
        advertisement,
        True,
        0.0,
        -40,
    )


class FakeProbe(ProbeTransport):
    """Probe double that answers with a fixed identification frame."""

    def __init__(self, info: DeviceInfo | None = DEVICE_INFO) -> None:
        """Initialize with the result of the probe."""
        super().__init__()
        self.device_info = info
        self.connected_to: str | None = None
        self.disconnected = False

    async def async_probe(self, hass, ble_device, name):
        """Record the target, no bluetooth involved."""
        self.connected_to = ble_device.address

    async def async_disconnect(self) -> None:
        """Record the disconnect."""
        self.disconnected = True


@contextmanager
def _probe_success(info: DeviceInfo | None = DEVICE_INFO):
    """Pretend the BMS answered with the identification frame."""
    transport = FakeProbe(info)
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_ble_device_from_address",
            return_value=BLEDevice(DISPLAY_ADDRESS, "JK_B2A8S20P", None),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.ProbeTransport",
            return_value=transport,
        ),
        patch("custom_components.jk_bms_ble.JkBmsCoordinator.async_start"),
        patch("custom_components.jk_bms_ble.JkBmsCoordinator.async_stop"),
    ):
        yield transport


async def test_bluetooth_discovery(hass: HomeAssistant) -> None:
    """A discovered JK BMS is confirmed and creates an entry."""
    with _probe_success():
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=build_service_info(),
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "bluetooth_confirm"
        assert result["description_placeholders"]["model"] == "JK_B2A8S20P"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "JK_B2A8S20P"
    assert result["data"] == {CONF_ADDRESS: ADDRESS}


class MockConfigEntries(dict):
    """Minimal stand-in for the entry manager, no setup is triggered."""

    def entries(self):
        return list(self.values())

    def get_entries_for_domain(self, domain: str):
        return [entry for entry in self.values() if entry.domain == domain]

    def get_entry_by_domain_and_unique_id(self, domain: str, unique_id: str):
        for entry in self.values():
            if entry.domain == domain and entry.unique_id == unique_id:
                return entry
        return None


async def test_bluetooth_discovery_duplicate(hass: HomeAssistant) -> None:
    """A known device does not start a second flow."""
    entry = config_entries.ConfigEntry(
        version=1,
        minor_version=1,
        domain=DOMAIN,
        title="JK_B2A8S20P",
        data={CONF_ADDRESS: ADDRESS},
        source=config_entries.SOURCE_BLUETOOTH,
        unique_id=ADDRESS,
        discovery_keys={},
        options={},
        subentries_data={},
    )
    hass.config_entries._entries = MockConfigEntries({entry.entry_id: entry})
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=build_service_info(),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_without_devices(hass: HomeAssistant) -> None:
    """Without visible devices the flow aborts."""
    with patch(
        "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
        return_value=[],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_user_manual_setup(hass: HomeAssistant) -> None:
    """The manual step lists the device and creates the entry."""
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            return_value=[build_service_info()],
        ),
        _probe_success() as transport,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        assert result["type"] is FlowResultType.FORM
        schema_keys = [str(key) for key in result["data_schema"].schema]
        assert CONF_ADDRESS in schema_keys
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: ADDRESS},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS}
    assert transport.connected_to == DISPLAY_ADDRESS
    assert transport.disconnected is True


async def test_user_probe_fails(hass: HomeAssistant) -> None:
    """A device that is not reachable is reported as an error."""
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            return_value=[build_service_info()],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_ble_device_from_address",
            return_value=None,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: ADDRESS},
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "device_not_found"}


def test_jk_name_matching() -> None:
    """Only JK names are pre-sorted as BMS candidates."""
    assert looks_like_jk_bms("JK_B2A8S20P")
    assert looks_like_jk_bms("jk-b2a8s20p")
    assert not looks_like_jk_bms("JBL Flip")
    assert not looks_like_jk_bms("JK")
    assert not looks_like_jk_bms(None)
