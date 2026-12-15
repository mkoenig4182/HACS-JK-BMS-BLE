"""Tests for the JK02 frame assembly and decoding."""

from __future__ import annotations

import pytest

from custom_components.jk_bms_ble import protocol


def _chunks(data: bytes, size: int) -> list[bytes]:
    return [data[index : index + size] for index in range(0, len(data), size)]


def test_known_commands() -> None:
    """The read commands are stable and match the vendor app."""
    assert protocol.build_command(protocol.CMD_DEVICE_INFO).hex() == (
        "aa5590eb97" + "00" * 14 + "11"
    )
    assert protocol.build_command(protocol.CMD_CELL_INFO).hex() == (
        "aa5590eb96" + "00" * 14 + "10"
    )
    assert protocol.build_command(protocol.REG_CHARGING_SWITCH, 1, 4).hex() == (
        "aa5590eb1d0401000000" + "00" * 9 + "9c"
    )


def test_command_checksum() -> None:
    """Every command carries the 8 bit sum of its first 19 bytes."""
    command = protocol.build_command(0x1F, 1, 4)
    assert protocol.checksum(command[:19]) == command[19]


@pytest.mark.parametrize("size", [20, 128, 172, 244, 300])
def test_assembler_any_chunk_size(cell_data_frame: bytes, size: int) -> None:
    """Frames are rebuilt independent of the chunk size."""
    assembler = protocol.FrameAssembler()
    frames = [
        frame
        for chunk in _chunks(cell_data_frame, size)
        for frame in assembler.feed(chunk)
    ]
    assert frames == [cell_data_frame]


def test_assembler_ignores_keepalive_and_padding(cell_data_frame: bytes) -> None:
    """The module keep alive and trailing zeros do not disturb the stream."""
    assembler = protocol.FrameAssembler()
    stream = protocol.KEEPALIVE + cell_data_frame + bytes(20)
    frames = [
        frame for chunk in _chunks(stream, 128) for frame in assembler.feed(chunk)
    ]
    assert frames == [cell_data_frame]


def test_assembler_drops_bad_checksum(cell_data_frame: bytes) -> None:
    """A corrupted frame is discarded and counted."""
    broken = bytearray(cell_data_frame)
    broken[100] ^= 0xFF
    assembler = protocol.FrameAssembler()
    frames = [
        frame
        for chunk in _chunks(bytes(broken), 128)
        for frame in assembler.feed(chunk)
    ]
    assert frames == []
    assert assembler.checksum_errors == 1


def test_assembler_resyncs_after_torn_frame(cell_data_frame: bytes) -> None:
    """A frame that never completes costs only one frame."""
    assembler = protocol.FrameAssembler()
    assert assembler.feed(cell_data_frame[:120]) == []
    frames = [
        frame
        for chunk in _chunks(cell_data_frame, 128)
        for frame in assembler.feed(chunk)
    ]
    assert frames == [cell_data_frame]


def test_decode_cell_data(cell_data_frame: bytes) -> None:
    """The known frame decodes into plausible values."""
    data = protocol.decode_cell_data(cell_data_frame)
    assert protocol.is_valid_frame(cell_data_frame)
    assert 2.5 < sum(data.cell_voltages) < 60
    assert len(data.cell_voltages) == 8
    assert data.total_voltage == pytest.approx(sum(data.cell_voltages), abs=0.05)
    assert 0 <= data.state_of_charge <= 100
    assert data.power == pytest.approx(
        data.total_voltage * data.current,
        rel=0.05,
        abs=5,
    )
    assert 0 <= data.delta_cell_voltage < 1
    assert data.errors == ()
    assert 1 <= data.max_voltage_cell <= 8
    assert 1 <= data.min_voltage_cell <= 8


def test_decode_settings(settings_frame: bytes) -> None:
    """The settings frame reports the switch states and the cell count."""
    settings = protocol.decode_settings(settings_frame)
    assert settings.cell_count == 8
    assert settings.charging_switch is True
    assert settings.discharging_switch is True
    assert settings.balancer_switch is True
    assert settings.nominal_capacity > 0


def test_decode_device_info(cell_data_frame: bytes) -> None:
    """A device info frame is decoded without the passcodes."""
    frame = bytearray(cell_data_frame)
    frame[4] = protocol.FRAME_DEVICE_INFO
    frame[6:22] = b"JK_B2A8S20P".ljust(16, b"\x00")
    frame[22:30] = b"11.XA".ljust(8, b"\x00")
    frame[30:38] = b"11.48".ljust(8, b"\x00")
    frame[46:62] = b"Battery".ljust(16, b"\x00")
    frame[78:86] = b"230915".ljust(8, b"\x00")
    frame[86:102] = b"SN1234567890".ljust(16, b"\x00")
    frame[62:78] = b"super-secret-pin"
    frame[298] = 0
    frame[299] = protocol.checksum(frame[:299])
    info = protocol.decode_device_info(bytes(frame))
    assert info.model == "JK_B2A8S20P"
    assert info.hardware_version == "11.XA"
    assert info.software_version == "11.48"
    assert info.name == "Battery"
    assert info.manufacturing_date == "230915"
    assert info.serial_number == "SN1234567890"
    assert "secret" not in repr(info)


def test_temperature_not_connected() -> None:
    """A disconnected probe reported as -200 °C becomes None."""
    assert protocol._temperature(-2000) is None
    assert protocol._temperature(253) == 25.3


def test_decode_settings_fields(settings_frame: bytes) -> None:
    """The settings decoder exposes all control and protection fields."""
    settings = protocol.decode_settings(settings_frame)
    assert settings.smart_sleep_voltage == pytest.approx(3.5)
    assert settings.cell_undervoltage_protection == pytest.approx(2.6)
    assert settings.cell_overvoltage_protection == pytest.approx(3.6)
    assert settings.max_charge_current == pytest.approx(150.0)
    assert settings.max_discharge_current == pytest.approx(200.0)
    assert settings.nominal_capacity == pytest.approx(360.0)
    assert settings.cell_count == 8
    assert settings.device_address == 1
    assert settings.display_always_on is True
    assert settings.disable_pcl_module is True
    assert settings.discharge_ocp_ii is True
    assert settings.heating_switch is False
    assert settings.heating_start_temperature == 2
    assert settings.heating_stop_temperature == 5
    assert settings.smart_sleep_delay == 24
    assert settings.discharge_undertemperature_protection == -35
    assert settings.discharge_undertemperature_recovery == -30


def test_decode_cell_data_new_fields(cell_data_frame: bytes) -> None:
    """The extended cell data decoder fills the diagnostic fields."""
    data = protocol.decode_cell_data(cell_data_frame)
    assert data.enabled_cells_mask == 0xFF
    assert data.temperature_sensor_presence == 0xFF
    assert data.temperature_3 is None
    assert data.temperature_4 is None
    assert data.temperature_5 == pytest.approx(13.4)
    assert data.heater is False
    assert data.precharging is False
    assert data.charger_plugged is False
    assert data.pcl_module is False
    assert data.device_time > 1_700_000_000
    assert data.frame_counter == cell_data_frame[5]


def test_setting_encode_and_match(settings_frame: bytes) -> None:
    """Encoders use the scale and readback comparison tolerates rounding."""
    settings = protocol.decode_settings(settings_frame)
    by_key = {item.key: item for item in protocol.WRITABLE_SETTINGS}
    definition = by_key["max_charge_current"]
    assert protocol.encode_setting_value(definition, 150.0) == 150000
    assert protocol.setting_matches(definition, settings, 150.0) is True
    assert protocol.setting_matches(definition, settings, 151.0) is False
    switch = by_key["heating_switch"]
    assert protocol.encode_setting_value(switch, True) == 1
    assert protocol.setting_matches(switch, settings, False) is True
    select = by_key["multiplexed_port_mode"]
    assert protocol.encode_setting_value(select, "RS485") == 1
    assert protocol.setting_matches(select, settings, "CAN") is True
    temperature = by_key["charge_overtemperature_protection"]
    assert protocol.encode_setting_value(temperature, -5.5) == -55


def test_supported_commands_bitmask(cell_data_frame: bytes) -> None:
    """Supported commands use bit N of the little-endian mask in the frame."""
    frame = bytearray(cell_data_frame)
    frame[4] = protocol.FRAME_DEVICE_INFO
    mask = (1 << protocol.REG_CHARGING_SWITCH) | (1 << protocol.REG_NOMINAL_CAPACITY)
    frame[150:182] = mask.to_bytes(32, "little")
    frame[299] = protocol.checksum(frame[:299])
    info = protocol.decode_device_info(bytes(frame))
    assert info.supported_commands_reported is True
    assert info.supports_command(protocol.REG_CHARGING_SWITCH) is True
    assert info.supports_command(protocol.REG_NOMINAL_CAPACITY) is True
    assert info.supports_command(protocol.REG_PORT_MODE) is False
    assert protocol.DeviceInfo().supports_command(protocol.REG_PORT_MODE) is True


def test_acknowledgements_keep_status() -> None:
    """Acknowledgement frames expose the status byte."""
    frame = bytearray(20)
    frame[0:4] = protocol.COMMAND_HEADER
    frame[4] = protocol.ACK_READY
    frame[5] = 1
    frame[6] = 0x02
    frame[19] = protocol.checksum(frame[:19])
    assert protocol.find_acknowledgements(bytes(frame)) == ((0x02, 0),)


def test_encode_time_uses_the_jk_epoch() -> None:
    """The clock counts seconds since 2020-01-01 (UTC+8)."""
    assert protocol.encode_time(protocol.JK_TIME_EPOCH) == 0
    assert protocol.encode_time(protocol.JK_TIME_EPOCH + 3600) == 3600
    assert protocol.encode_time(0) == 0
    command = protocol.build_command(protocol.REG_TIME_SYNC, 3600, 4)
    assert command[4] == 0x6C
    assert command[6:10] == (3600).to_bytes(4, "little")
