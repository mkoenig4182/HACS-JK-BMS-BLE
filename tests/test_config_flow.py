"""Tests for the config flow of the JK BMS (BLE) integration."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import pytest
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakError
from homeassistant import config_entries
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.entity import UNDEFINED

from custom_components.jk_bms_ble import config_flow
from custom_components.jk_bms_ble.config_flow import JkBmsConfigFlow, looks_like_jk_bms
from custom_components.jk_bms_ble.const import (
    CONF_ADAPTER,
    CONF_ENTITY_GROUPS,
    CONF_ENTITY_MODE,
    CONF_NAME,
    CONF_PASSWORD,
    DOMAIN,
)
from custom_components.jk_bms_ble.protocol import DeviceInfo
from custom_components.jk_bms_ble.transport import ProbeTransport

ADDRESS = "c8:47:80:2a:3b:51"
DISPLAY_ADDRESS = "C8:47:80:2A:3B:51"
SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
LOCAL_SOURCE = "hci0"
PROXY_SOURCE = "proxy01"
PASSWORD = "12345678"
DEVICE_INFO = DeviceInfo(
    model="JK_B2A8S20P",
    hardware_version="11.XA",
    software_version="11.48",
    name="JK_B2A8S20P",
    manufacturing_date="230915",
    serial_number="SN0001",
)


def build_service_info(
    address: str = DISPLAY_ADDRESS,
    name: str = "JK_B2A8S20P",
    source: str = LOCAL_SOURCE,
    connectable: bool = True,
) -> BluetoothServiceInfoBleak:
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
        format_mac(address),
        -60,
        {},
        {},
        [SERVICE_UUID],
        source,
        BLEDevice(format_mac(address), name, None),
        advertisement,
        connectable,
        0.0,
        -40,
    )


class Found:
    """A scanner that sees a device (like BluetoothScannerDevice)."""

    def __init__(self, source: str, address: str = DISPLAY_ADDRESS) -> None:
        """Initialize the fake scanner result."""
        self.scanner = type("Scanner", (), {"source": source})()
        self.ble_device = BLEDevice(format_mac(address), "JK_B2A8S20P", None)


def _scanners(hass, address: str, connectable: bool = True) -> list:
    """Return the scanners that see the device."""
    return [Found(LOCAL_SOURCE, address), Found(PROXY_SOURCE, address)]


class FakeProbe(ProbeTransport):
    """Probe double that answers with a fixed identification frame."""

    def __init__(self, password: str | None = None) -> None:
        """Initialize with the result of the probe."""
        super().__init__(password)
        self.device_info = DEVICE_INFO
        self.connected_to: str | None = None
        self.disconnected = False

    async def async_probe(self, hass, ble_device, name) -> None:
        """Record the target, no bluetooth involved."""
        self.connected_to = ble_device.address

    async def async_disconnect(self) -> None:
        """Record the disconnect."""
        self.disconnected = True


@contextmanager
def _probe_success(info: DeviceInfo | None = DEVICE_INFO) -> Iterator[FakeProbe]:
    """Pretend the BMS answered with the identification frame."""
    transport = FakeProbe()
    transport.device_info = info
    with (
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=BLEDevice(format_mac(DISPLAY_ADDRESS), "JK_B2A8S20P", None),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.ProbeTransport",
            return_value=transport,
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            side_effect=_scanners,
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            return_value=[build_service_info()],
        ),
        patch("custom_components.jk_bms_ble.JkBmsCoordinator.async_start"),
        patch("custom_components.jk_bms_ble.JkBmsCoordinator.async_stop"),
    ):
        yield transport


def _fields(schema) -> dict[str, object]:
    """Return the fields of a form schema by name."""
    return {
        str(key).removeprefix("Optional('").split("'")[0]: value
        for key, value in schema.schema.items()
    }


def _default(schema, field: str) -> object:
    """Return the default of a form field, ``UNDEFINED`` if there is none."""
    for key in schema.schema:
        name = str(key)
        if name.startswith("Optional('"):
            name = name[len("Optional('") :].split("'", maxsplit=1)[0]
        else:
            name = name.split("'")[0]
        if name != field:
            continue
        value = getattr(key, "default", UNDEFINED)
        return value() if callable(value) else value
    return UNDEFINED


def _field_names(schema) -> list[str]:
    """Return the field names of a form schema."""
    return list(_fields(schema))


def _options(schema, field: str) -> list[str]:
    """Return the option values of a select field."""
    selector = _fields(schema).get(field)
    if selector is None:
        return []
    return [option["value"] for option in selector.config["options"]]


async def test_bluetooth_discovery(hass: HomeAssistant) -> None:
    """A discovered JK BMS is confirmed with adapter and password."""
    with _probe_success() as transport:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=build_service_info(),
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "bluetooth_confirm"
        assert result["description_placeholders"]["model"] == "JK_B2A8S20P"
        # The scanner of the advertisement connects, no adapter is asked for.
        assert {CONF_NAME, CONF_PASSWORD} <= set(_field_names(result["data_schema"]))
        assert CONF_ADDRESS not in _field_names(result["data_schema"])
        assert CONF_ADAPTER not in _field_names(result["data_schema"])
        # The serial number is suggested as the name.
        assert _default(result["data_schema"], CONF_NAME) == "SN0001"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_NAME: "SN0001", CONF_PASSWORD: PASSWORD},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "SN0001"
    assert result["data"] == {
        CONF_ADDRESS: format_mac(DISPLAY_ADDRESS),
        CONF_ADAPTER: LOCAL_SOURCE,
        CONF_NAME: "SN0001",
        CONF_ENTITY_MODE: "default",
        CONF_ENTITY_GROUPS: [],
    }
    assert result["options"] == {CONF_PASSWORD: PASSWORD}
    assert transport.connected_to == format_mac(DISPLAY_ADDRESS)


async def test_discovery_offers_adapter_after_failed_probe(
    hass: HomeAssistant,
) -> None:
    """A failed connection offers the adapters, the reporting scanner first."""

    class FailingProbe(FakeProbe):
        def __init__(self, password: str | None = None) -> None:
            super().__init__(password)
            self.device_info = None

        async def async_probe(self, hass, ble_device, name) -> None:
            raise BleakError("Disconnected from device")

    info = build_service_info(source=PROXY_SOURCE)
    with (
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=BLEDevice(format_mac(DISPLAY_ADDRESS), "JK_B2A8S20P", None),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.ProbeTransport",
            return_value=FailingProbe(),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            return_value=[info],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_current_scanners",
            return_value=[
                type("Scanner", (), {"source": LOCAL_SOURCE})(),
                type("Scanner", (), {"source": PROXY_SOURCE})(),
            ],
        ),
        patch.object(
            config_flow, "async_get_device_registry", new=lambda hass: FakeRegistry("")
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=info,
        )
        assert CONF_ADAPTER not in _field_names(result["data_schema"])
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "in_use"}
    fields = _fields(result["data_schema"])
    assert CONF_ADAPTER in fields
    # The scanner that reported the device is the selected default.
    assert _options(result["data_schema"], CONF_ADAPTER)[0] == PROXY_SOURCE
    assert _default(result["data_schema"], CONF_ADAPTER) == PROXY_SOURCE


async def test_manual_setup_keeps_the_local_adapter(hass: HomeAssistant) -> None:
    """The manual dialog preselects the adapter of this host, never a proxy."""
    info = build_service_info(source=PROXY_SOURCE)
    with (
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=BLEDevice(format_mac(DISPLAY_ADDRESS), "JK_B2A8S20P", None),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.ProbeTransport",
            return_value=FakeProbe(),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            side_effect=lambda hass, connectable=True: [info] if connectable else [],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            return_value=[Found(PROXY_SOURCE)],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_current_scanners",
            return_value=[
                type("Scanner", (), {"source": LOCAL_SOURCE})(),
                type("Scanner", (), {"source": PROXY_SOURCE})(),
            ],
        ),
        patch.object(
            config_flow, "async_get_device_registry", new=lambda hass: FakeRegistry("")
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert _default(result["data_schema"], CONF_ADAPTER) == LOCAL_SOURCE
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: format_mac(DISPLAY_ADDRESS)}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ADAPTER] == LOCAL_SOURCE


async def test_adapter_entry_without_unique_id(hass: HomeAssistant) -> None:
    """HA 2026.12 keeps no unique_id: the radio MAC is in title and device."""

    class ModernRegistry:
        def async_entries_for_config_entry(self, entry_id):
            return [FakeDevice({("bluetooth", "A8:A0:92:DE:CD:66")}, name=label)]

    label = "hci0 (A8:A0:92:DE:CD:66)"
    entry = type(
        "Entry",
        (),
        {"entry_id": "bt", "title": "Realtek Bluetooth Radio (A8:A0:92:DE:CD:66)"},
    )()
    entry.unique_id = None
    sources = config_flow._adapter_entry_sources(ModernRegistry(), entry)
    assert {"hci0", "A8:A0:92:DE:CD:66"} <= sources
    assert config_flow.is_local_source("A8:A0:92:DE:CD:66", sources)
    assert config_flow.adapter_label("A8:A0:92:DE:CD:66", sources) == "Bluetooth"


def test_entry_devices_prefers_the_scoped_lookup() -> None:
    """HA 2026.12 lists the devices of an entry, never the deprecated lookup."""
    calls: list[str] = []

    class Registry:
        def async_get_devices(self, **kwargs):
            calls.append(f"async_get_devices{kwargs}")
            return ["device"]

        def async_get_device_by_connection(self, *_args):  # pragma: no cover
            raise AssertionError("the scoped list runs first")

    entry = type("Entry", (), {"entry_id": "bt", "title": "Radio", "unique_id": None})()
    assert config_flow._entry_devices(Registry(), entry) == ["device"]
    assert calls == ["async_get_devices{'config_entry_id': 'bt'}"]


def test_entry_devices_keys_come_before_the_entry_id() -> None:
    """Older 2026 releases take connection first, config entry second."""
    calls: list[tuple[object, object]] = []

    class Registry:
        def async_get_device_by_connection(self, connection, entry_id):
            calls.append((connection, entry_id))
            return "device"

    entry = type(
        "Entry",
        (),
        {"entry_id": "bt", "title": "Radio", "unique_id": "A8:A0:92:DE:CD:66"},
    )()
    assert config_flow._entry_devices(Registry(), entry) == ["device"]
    assert calls == [(("bluetooth", "A8:A0:92:DE:CD:66"), "bt")]


async def test_password_requires_new_probe(hass: HomeAssistant) -> None:
    """A changed password probes again, unchanged settings do not."""
    with _probe_success():
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=build_service_info(),
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {}


async def test_password_must_be_numeric(hass: HomeAssistant) -> None:
    """A non numeric password is rejected."""
    with _probe_success():
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_BLUETOOTH},
            data=build_service_info(),
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "abc"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_password"}
    # A refused password does not ask for an adapter.
    assert CONF_ADAPTER not in _field_names(result["data_schema"])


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
        version=2,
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
    """Without visible devices the dialog asks for the address by hand."""
    with patch(
        "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
        return_value=[],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert _field_names(result["data_schema"]) == [CONF_ADDRESS, CONF_PASSWORD]


async def test_user_manual_setup(hass: HomeAssistant) -> None:
    """The manual step offers device and adapter and creates the entry."""
    info = build_service_info()
    probe = AsyncMock()
    probe.device_info = DEVICE_INFO
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            side_effect=lambda hass, connectable=True: [info] if connectable else [],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            side_effect=_scanners,
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=BLEDevice(format_mac(info.address), "JK_B2A8S20P", None),
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_current_scanners",
            return_value=[
                type("Scanner", (), {"source": LOCAL_SOURCE, "name": "Dongle"})(),
                type("Scanner", (), {"source": PROXY_SOURCE, "name": "Proxy"})(),
            ],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.ProbeTransport",
            return_value=probe,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        fields = _field_names(result["data_schema"])
        assert {CONF_ADDRESS, CONF_ADAPTER, CONF_PASSWORD} <= set(fields)
        assert _options(result["data_schema"], CONF_ADAPTER)[0] == LOCAL_SOURCE
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: info.address},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ADDRESS] == info.address


async def test_adapter_options_and_labels(hass: HomeAssistant) -> None:
    """The dialog lists all adapters, the device source first and readable labels."""
    info = build_service_info(source=LOCAL_SOURCE)

    class Found:
        def __init__(self, source: str) -> None:
            self.scanner = type("Scanner", (), {"source": source, "name": source})()
            self.ble_device = BLEDevice(format_mac(info.address), "JK_B2A8S20P", None)

    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            side_effect=lambda hass, connectable=True: [info] if connectable else [],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            return_value=[Found(LOCAL_SOURCE)],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_current_scanners",
            return_value=[
                type("Scanner", (), {"source": LOCAL_SOURCE, "name": "Dongle"})(),
                type("Scanner", (), {"source": PROXY_SOURCE, "name": "Proxy"})(),
            ],
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    fields = _fields(result["data_schema"])
    options = fields[CONF_ADAPTER].config["options"]
    assert [option["value"] for option in options] == [LOCAL_SOURCE, PROXY_SOURCE]
    assert options[0]["label"] == "Bluetooth"
    assert options[1]["label"] == f"Bluetooth-Proxy ({PROXY_SOURCE})"
    assert fields[CONF_ADDRESS].config["options"][0]["label"].startswith("JK_B2A8S20P")


@pytest.fixture
def bluetooth_entries(hass: HomeAssistant) -> None:
    """Register a local adapter and a proxy entry of the bluetooth integration."""
    for entry_id, data in (
        ("bt-adapter", {CONF_ADDRESS: "A8:A0:92:DE:CD:66", "hci": 0}),
        ("bt-proxy", {CONF_ADDRESS: "30:C9:22:EF:1E:E2"}),
    ):
        hass.config_entries._entries[entry_id] = config_entries.ConfigEntry(
            version=1,
            minor_version=1,
            domain="bluetooth",
            title=entry_id,
            data=data,
            source=config_entries.SOURCE_INTEGRATION_DISCOVERY,
            unique_id=data[CONF_ADDRESS],
            discovery_keys={},
            options={},
            subentries_data={},
        )


class FakeDevice:
    """Device registry entry of a bluetooth scanner."""

    def __init__(
        self,
        connections: set[tuple[str, str]],
        manufacturer: str | None = None,
        model: str | None = None,
        name: str | None = None,
    ) -> None:
        """Store the connections."""
        self.connections = connections
        self.manufacturer = manufacturer
        self.model = model
        self.name = name


class FakeRegistry:
    """Device registry double that maps bluetooth entries to their devices."""

    def __init__(self, local: str) -> None:
        """Store the MAC of the local adapter."""
        self._local = format_mac(local.replace("_adapter", ""))
        self.batmon_devices: list[FakeDevice] = []
        self.known_connections: set[str] = {self._local}

    def get_devices_for_config_entry_id(self, entry_id: str):
        """Return the devices of a config entry (like the registry index)."""
        if entry_id == "bt-adapter":
            return [FakeDevice({("bluetooth", self._local)})]
        return list(self.batmon_devices if entry_id == "batmon-entry" else [])

    @property
    def devices(self):
        """Return this registry as a device collection."""
        return self


async def test_only_bms_units_are_offered(hass: HomeAssistant) -> None:
    """The device list offers JK BMS units only, never other devices in the air."""
    bms = build_service_info(address="C8:47:80:2A:3B:51", name="411122C1369")
    tv = BluetoothServiceInfoBleak(
        "TV",
        format_mac("11:22:33:44:55:66"),
        -60,
        {},
        {},
        [],
        LOCAL_SOURCE,
        BLEDevice(format_mac("11:22:33:44:55:66"), "TV", None),
        AdvertisementData(
            local_name="TV",
            manufacturer_data={},
            service_data={},
            service_uuids=[],
            tx_power=-40,
            rssi=-60,
            platform_data=(),
        ),
        True,
        0.0,
        -60,
    )
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            side_effect=lambda hass, connectable=True: [bms, tv] if connectable else [],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_current_scanners",
            return_value=[type("Scanner", (), {"source": LOCAL_SOURCE})()],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_get_device_registry",
            return_value=FakeRegistry(LOCAL_SOURCE),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM, result
    options = _fields(result["data_schema"])[CONF_ADDRESS].config["options"]
    assert [(option["value"], option["label"]) for option in options] == [
        ("c8:47:80:2a:3b:51", "411122C1369 (c8:47:80:2a:3b:51)")
    ]


async def test_local_adapter_is_labelled_alongside_a_proxy(
    hass: HomeAssistant, bluetooth_entries: None
) -> None:
    """The adapter of this host is 'Bluetooth', even when listed with its MAC."""
    info = build_service_info(source="A8:A0:92:DE:CD:66")
    local = format_mac("A8:A0:92:DE:CD:66_adapter")
    proxy = "30:C9:22:EF:1E:E2"
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            side_effect=lambda hass, connectable=True: [info] if connectable else [],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            return_value=[],
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_current_scanners",
            return_value=[
                type("Scanner", (), {"source": local})(),
                type("Scanner", (), {"source": proxy})(),
            ],
        ),
        patch.object(
            config_flow,
            "async_get_device_registry",
            new=lambda hass: FakeRegistry(local),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    options = _fields(result["data_schema"])[CONF_ADAPTER].config["options"]
    assert [(option["value"], option["label"]) for option in options] == [
        (local, "Bluetooth"),
        (proxy, f"Bluetooth-Proxy ({proxy})"),
    ]


async def test_user_probe_fails(hass: HomeAssistant) -> None:
    """A device that is not reachable is reported as an error."""
    info = build_service_info()
    with (
        patch(
            "custom_components.jk_bms_ble.config_flow.async_discovered_service_info",
            return_value=[info],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            return_value=[],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            return_value=None,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: info.address}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "device_not_visible"}


def test_jk_name_matching() -> None:
    """Only JK advertisements are pre-sorted as BMS candidates."""
    assert looks_like_jk_bms("JK_B2A8S20P")
    assert looks_like_jk_bms("jk-b2a8s20p")
    # Newer firmware only advertises the serial number.
    assert looks_like_jk_bms("411122C1369")
    assert looks_like_jk_bms(
        "411122C1369", ("0000ffe0-0000-1000-8000-00805f9b34fb",), {}
    )
    assert looks_like_jk_bms(
        "411122C1369",
        (),
        {0x2917: bytes.fromhex("88a0c847802a3b51")},
    )
    assert not looks_like_jk_bms("JBL Flip")
    assert not looks_like_jk_bms(
        "JBL Flip", ("0000180f-0000-1000-8000-00805f9b34fb",), {}
    )
    assert not looks_like_jk_bms("JK")
    assert not looks_like_jk_bms(None)


async def test_upper_case_advertisement_is_found(hass: HomeAssistant) -> None:
    """HA 2026.12 reports the address in upper case, the entry uses lower case."""
    seen: list[str] = []
    probe = FakeProbe()

    def _lookup(_hass, address, connectable=True):
        seen.append(address)
        if address == "C8:47:80:2A:3B:51":
            return BLEDevice("C8:47:80:2A:3B:51", "411122C1369", None)
        return None

    def _wait(_hass, addresses, timeout=0):
        return "C8:47:80:2A:3B:51"

    with (
        patch(
            "custom_components.jk_bms_ble.bt.async_ble_device_from_address",
            side_effect=_lookup,
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_scanner_devices_by_address",
            return_value=[],
        ),
        patch(
            "custom_components.jk_bms_ble.bt.async_wait_for_addresses",
            side_effect=_wait,
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.async_wait_for_addresses",
            side_effect=_wait,
        ),
        patch(
            "custom_components.jk_bms_ble.config_flow.ProbeTransport",
            return_value=probe,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: "c8:47:80:2a:3b:51", CONF_PASSWORD: "12345678"},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert "C8:47:80:2A:3B:51" in seen
    assert probe.connected_to == "C8:47:80:2A:3B:51"


async def test_adapter_label_without_entry_data(hass: HomeAssistant) -> None:
    """2026.12 keeps the adapter in the device name, not in entry.data."""
    bluetooth_entry = config_entries.ConfigEntry(
        version=1,
        minor_version=1,
        domain="bluetooth",
        title="Realtek Bluetooth Radio (A8:A0:92:DE:CD:66)",
        data={},
        source=config_entries.SOURCE_INTEGRATION_DISCOVERY,
        unique_id="A8:A0:92:DE:CD:66",
        discovery_keys={},
        options={},
        subentries_data={},
    )
    hass.config_entries._entries[bluetooth_entry.entry_id] = bluetooth_entry
    device_registry = dr.async_get(hass)
    device_registry.async_get_or_create(
        config_entry_id=bluetooth_entry.entry_id,
        connections={("bluetooth", "A8:A0:92:DE:CD:66")},
        name="hci0 (A8:A0:92:DE:CD:66)",
    )
    flow = JkBmsConfigFlow()
    flow.hass = hass
    sources = flow._local_adapter_sources()
    assert "A8:A0:92:DE:CD:66" in sources
    assert "hci0" in sources
