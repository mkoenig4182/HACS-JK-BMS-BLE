r"""JK-BMS BLE protocol (JK02, 32-cell frame layout).

Pure Python, no I/O, so it can be unit tested without a device.

* Commands are 20 byte packets starting with ``AA 55 90 EB``.
* Replies are 300 byte frames starting with ``55 AA EB 90``, byte 4 is the
  frame type (0x01 settings, 0x02 cell data, 0x03 device info) and the last
  byte is the 8 bit sum of the bytes in front of it.
* The BMS splits frames across BLE notifications and mixes the module keep
  alive (``AT\\r\\n``) between them, see :class:`FrameAssembler`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Final

SERVICE_UUID: Final = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC_UUID: Final = "0000ffe1-0000-1000-8000-00805f9b34fb"
# Some BLE modules expose a separate notify characteristic, see protocol notes.
CHARACTERISTIC_UUID_NOTIFY_FALLBACK: Final = "0000ffe2-0000-1000-8000-00805f9b34fb"

FRAME_HEADER: Final = bytes((0x55, 0xAA, 0xEB, 0x90))
FRAME_LEN: Final = 300
FRAME_SETTINGS: Final = 0x01
FRAME_CELL_DATA: Final = 0x02
FRAME_DEVICE_INFO: Final = 0x03

COMMAND_HEADER: Final = bytes((0xAA, 0x55, 0x90, 0xEB))
COMMAND_LEN: Final = 20

CMD_CELL_INFO: Final = 0x96
CMD_DEVICE_INFO: Final = 0x97
# Settings/MOS writes are only accepted after the settings password was sent
# with register 0xA0 (field reports; not every firmware asks for it).
REG_SETTINGS_PASSWORD: Final = 0xA0
ACK_READY: Final = 0xC8
ACK_SUCCESS: Final = 0x01

# Holding registers for the switches (JK02_32S layout).
REG_CHARGING_SWITCH: Final = 0x1D
REG_DISCHARGING_SWITCH: Final = 0x1E
REG_BALANCER_SWITCH: Final = 0x1F

# Writable setting registers (names match the supported commands bitmask).
REG_SMART_SLEEP_VOLTAGE: Final = 0x01
REG_CELL_UV_PROTECTION: Final = 0x02
REG_CELL_UV_RECOVERY: Final = 0x03
REG_CELL_OV_PROTECTION: Final = 0x04
REG_CELL_OV_RECOVERY: Final = 0x05
REG_BALANCE_TRIGGER_VOLTAGE: Final = 0x06
REG_SOC100_VOLTAGE: Final = 0x07
REG_SOC0_VOLTAGE: Final = 0x08
REG_REQUEST_CHARGE_VOLTAGE: Final = 0x09
REG_REQUEST_FLOAT_VOLTAGE: Final = 0x0A
REG_POWER_OFF_VOLTAGE: Final = 0x0B
REG_MAX_CHARGE_CURRENT: Final = 0x0C
REG_CHARGE_OCP_DELAY: Final = 0x0D
REG_CHARGE_OCP_RECOVERY: Final = 0x0E
REG_MAX_DISCHARGE_CURRENT: Final = 0x0F
REG_DISCHARGE_OCP_DELAY: Final = 0x10
REG_DISCHARGE_OCP_RECOVERY: Final = 0x11
REG_SCP_RECOVERY: Final = 0x12
REG_MAX_BALANCE_CURRENT: Final = 0x13
REG_CHARGE_OTP: Final = 0x14
REG_CHARGE_OTP_RECOVERY: Final = 0x15
REG_DISCHARGE_OTP: Final = 0x16
REG_DISCHARGE_OTP_RECOVERY: Final = 0x17
REG_CHARGE_UTP: Final = 0x18
REG_CHARGE_UTP_RECOVERY: Final = 0x19
REG_MOSFET_OTP: Final = 0x1A
REG_MOSFET_OTP_RECOVERY: Final = 0x1B
REG_CELL_COUNT: Final = 0x1C
REG_NOMINAL_CAPACITY: Final = 0x20
REG_SCP_DELAY: Final = 0x21
REG_BALANCING_START_VOLTAGE: Final = 0x22
REG_PRECHARGE_TIME: Final = 0x25
REG_HEATING_SWITCH: Final = 0x27
REG_DISABLE_TEMPERATURE_SENSORS: Final = 0x28
REG_GPS_HEARTBEAT: Final = 0x29
REG_PORT_MODE: Final = 0x2A
REG_DISPLAY_ALWAYS_ON: Final = 0x2B
REG_SPECIAL_CHARGER: Final = 0x2C
REG_SMART_SLEEP: Final = 0x2D
REG_DISABLE_PCL_MODULE: Final = 0x2E
REG_TIMED_STORED_DATA: Final = 0x2F
REG_CHARGING_FLOAT_MODE: Final = 0x30
REG_DRY_CONTACT_INTERMITTENT: Final = 0x32
REG_DISCHARGE_OCP_II: Final = 0x33
REG_DISCHARGE_OCP_III: Final = 0x34
REG_GPS_LOCKED_CHARGING: Final = 0x35
REG_GPS_LOCKED_DISCHARGING: Final = 0x36
REG_HEATING_START_TEMP: Final = 0x37
REG_HEATING_STOP_TEMP: Final = 0x38
REG_SMART_SLEEP_DELAY: Final = 0x39
REG_DISCHARGE_UTP: Final = 0x3A
REG_DISCHARGE_UTP_RECOVERY: Final = 0x3B
# Sets the clock of the BMS (only models with a real-time clock answer it).
REG_TIME_SYNC: Final = 0x6C

# Risky commands deliberately not exposed: 0x64 voltage calibration,
# 0x67 current calibration, 0x68..0x6A chemistry presets, 0x6B emergency,
# 0x6E/0x6F SOC/SOH calibration, 0x9B device name,
# 0x9C device password, 0x9D factory reset, 0x9F/0xA2 user data,
# 0xA0 settings password, 0xA3 erase all data.

# The BMS clock counts seconds since 2020-01-01 00:00:00 UTC+8.
JK_TIME_EPOCH: Final = 1577808000

MAX_CELLS: Final = 32
KEEPALIVE: Final = b"AT\r\n"
# The BMS sends this frame once it is awake (attached to a reply in v19.05).
READY_FRAME: Final = COMMAND_HEADER + bytes((0xC8, 0x01, 0x01)) + bytes(12) + b"\x44"
# The BMS reports -2000 for a temperature sensor that is not connected.
TEMPERATURE_NOT_CONNECTED: Final = -200.0


def encode_time(timestamp: int) -> int:
    """Return the clock value of the BMS for a unix timestamp."""
    return max(0, min(timestamp - JK_TIME_EPOCH, 0xFFFFFFFF))


def checksum(data: bytes | bytearray) -> int:
    """Return the 8 bit sum of ``data``."""
    return sum(data) & 0xFF


def build_command(register: int, value: int = 0, length: int = 0) -> bytes:
    """Build a 20 byte command frame."""
    packet = bytearray(COMMAND_LEN)
    packet[0:4] = COMMAND_HEADER
    packet[4] = register & 0xFF
    packet[5] = length & 0xFF
    if length:
        packet[6 : 6 + min(length, 4)] = (value & 0xFFFFFFFF).to_bytes(4, "little")[
            : min(length, 4)
        ]
    packet[19] = checksum(packet[:19])
    return bytes(packet)


class FrameAssembler:
    """Rebuild 300 byte frames from BLE notification chunks."""

    __slots__ = ("_buffer", "checksum_errors", "frames")

    def __init__(self) -> None:
        """Initialize the assembler."""
        self._buffer = bytearray()
        self.checksum_errors = 0
        self.frames = 0

    def reset(self) -> None:
        """Drop a partially received frame (for example on disconnect)."""
        self._buffer.clear()

    def feed(self, chunk: bytes | bytearray) -> list[bytes]:
        """Add one notification and return the frames it completed."""
        # Keepalives ("AT\r\n") and the ready frame are not measurements.
        if chunk and chunk == KEEPALIVE * (len(chunk) // len(KEEPALIVE)):
            return []
        if READY_FRAME in bytes(chunk):
            chunk = bytes(chunk).replace(READY_FRAME, b"")
        if chunk[:4] == FRAME_HEADER:
            self._buffer.clear()
        self._buffer.extend(chunk)
        frames: list[bytes] = []
        while True:
            start = self._buffer.find(FRAME_HEADER)
            if start < 0:
                del self._buffer[: max(0, len(self._buffer) - (len(FRAME_HEADER) - 1))]
                break
            del self._buffer[:start]
            if len(self._buffer) < FRAME_LEN:
                break
            frame = bytes(self._buffer[:FRAME_LEN])
            if checksum(frame[: FRAME_LEN - 1]) == frame[FRAME_LEN - 1]:
                frames.append(frame)
                self.frames += 1
                del self._buffer[:FRAME_LEN]
            else:
                self.checksum_errors += 1
                del self._buffer[: len(FRAME_HEADER)]
        return frames


def _u16(frame: bytes, offset: int) -> int:
    return struct.unpack_from("<H", frame, offset)[0]


def _i16(frame: bytes, offset: int) -> int:
    return struct.unpack_from("<h", frame, offset)[0]


def _u32(frame: bytes, offset: int) -> int:
    return struct.unpack_from("<I", frame, offset)[0]


def _i32(frame: bytes, offset: int) -> int:
    return struct.unpack_from("<i", frame, offset)[0]


def _text(frame: bytes, start: int, end: int) -> str:
    return (
        frame[start:end].split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
    )


def _temperature(raw: int) -> float | None:
    """Return the temperature in °C or None for a disconnected probe."""
    value = raw / 10.0
    return None if value <= TEMPERATURE_NOT_CONNECTED else value


@dataclass(slots=True, frozen=True)
class CellData:
    """Live measurements (frame type 0x02)."""

    cell_voltages: tuple[float, ...] = ()
    cell_resistances: tuple[float, ...] = ()
    enabled_cells_mask: int = 0
    average_cell_voltage: float = 0.0
    delta_cell_voltage: float = 0.0
    max_voltage_cell: int = 0
    min_voltage_cell: int = 0
    mosfet_temperature: float | None = None
    temperature_1: float | None = None
    temperature_2: float | None = None
    temperature_3: float | None = None
    temperature_4: float | None = None
    temperature_5: float | None = None
    temperature_sensor_presence: int = 0
    total_voltage: float = 0.0
    power: float = 0.0
    current: float = 0.0
    balance_current: float = 0.0
    heating_current: float = 0.0
    balancing: bool = False
    precharging: bool = False
    state_of_charge: int = 0
    capacity_remaining: float = 0.0
    nominal_capacity: float = 0.0
    cycle_count: int = 0
    total_charging_cycle_capacity: float = 0.0
    state_of_health: int = 0
    total_runtime: int = 0
    charging_mosfet: bool = True
    discharging_mosfet: bool = True
    heater: bool = False
    charger_plugged: bool = False
    pcl_module: bool = False
    emergency_time_countdown: int = 0
    smart_sleep_countdown: int = 0
    discharge_ocp_recovery_countdown: int = 0
    discharge_scp_recovery_countdown: int = 0
    charge_ocp_recovery_countdown: int = 0
    charge_scp_recovery_countdown: int = 0
    cell_uvp_recovery_countdown: int = 0
    cell_ovp_recovery_countdown: int = 0
    errors: tuple[int, ...] = ()
    balancer_status: int = 0
    switch_status_mask: int = 0
    user_alarm: int = 0
    user_alarm_2: int = 0
    wire_resistance_warning: int = 0
    discharge_current_correction: int = 0
    charge_current_sensor_voltage: float = 0.0
    discharge_current_sensor_voltage: float = 0.0
    battery_voltage_correction: float = 0.0
    battery_voltage_raw: float = 0.0
    device_time: int = 0
    detail_log_count: int = 0
    charge_status_time: int = 0
    charge_status: int = 0
    cell_type: int = 0
    frame_counter: int = 0
    raw: bytes = field(default=b"", repr=False)

    @property
    def cell_type_name(self) -> str:
        """Return the chemistry of the cells as an option value."""
        return CELL_TYPES.get(self.cell_type, CELL_TYPE_UNKNOWN)

    @property
    def charging(self) -> bool:
        """Return True while the battery is being charged."""
        return self.current > 0.05

    @property
    def discharging(self) -> bool:
        """Return True while the battery is being discharged."""
        return self.current < -0.05

    @property
    def error_mask(self) -> int:
        """Return the raw error bitmask."""
        return sum(1 << bit for bit in self.errors)

    @property
    def faults(self) -> tuple[str, ...]:
        """Return the active alarm bits as readable names."""
        return tuple(
            name
            for bit, name in ALARM_BITS.items()
            if self.errors and bit in self.errors
        )


def decode_cell_data(frame: bytes) -> CellData:
    """Decode a frame of type 0x02."""
    voltages: list[float] = []
    for index in range(MAX_CELLS):
        millivolt = _u16(frame, 6 + index * 2)
        if millivolt == 0:
            continue
        voltages.append(millivolt / 1000.0)
    resistances = [
        _u16(frame, 80 + index * 2) / 1000.0 for index in range(len(voltages))
    ]
    current = _i32(frame, 158) / 1000.0
    # The status frame carries the power unsigned, the sign comes from the current.
    raw_power = _u32(frame, 154) / 1000.0
    power = -raw_power if current < 0 else raw_power
    raw_device_time = _u32(frame, 262)
    return CellData(
        cell_voltages=tuple(round(value, 3) for value in voltages),
        cell_resistances=tuple(round(value, 4) for value in resistances),
        enabled_cells_mask=_u32(frame, 70),
        average_cell_voltage=_u16(frame, 74) / 1000.0,
        delta_cell_voltage=_u16(frame, 76) / 1000.0,
        max_voltage_cell=frame[78] + 1,
        min_voltage_cell=frame[79] + 1,
        mosfet_temperature=_temperature(_i16(frame, 144)),
        temperature_1=_temperature(_i16(frame, 162)),
        temperature_2=_temperature(_i16(frame, 164)),
        temperature_3=_temperature(_i16(frame, 258)),
        temperature_4=_temperature(_i16(frame, 256)),
        temperature_5=_temperature(_i16(frame, 254)),
        temperature_sensor_presence=frame[214],
        total_voltage=_u32(frame, 150) / 1000.0,
        power=round(power, 3),
        current=round(current, 3),
        balance_current=_i16(frame, 170) / 1000.0,
        heating_current=_i16(frame, 236) / 1000.0,
        balancing=frame[172] != 0,
        precharging=frame[191] != 0,
        state_of_charge=frame[173],
        capacity_remaining=_u32(frame, 174) / 1000.0,
        nominal_capacity=_u32(frame, 178) / 1000.0,
        cycle_count=_u32(frame, 182),
        total_charging_cycle_capacity=_u32(frame, 186) / 1000.0,
        state_of_health=frame[190],
        total_runtime=_u32(frame, 194),
        charging_mosfet=bool(frame[198]),
        discharging_mosfet=bool(frame[199]),
        heater=bool(frame[215]),
        charger_plugged=bool(frame[245]),
        pcl_module=bool(frame[274]),
        emergency_time_countdown=_u16(frame, 218),
        smart_sleep_countdown=_u32(frame, 270),
        discharge_ocp_recovery_countdown=_u16(frame, 202),
        discharge_scp_recovery_countdown=_u16(frame, 204),
        charge_ocp_recovery_countdown=_u16(frame, 206),
        charge_scp_recovery_countdown=_u16(frame, 208),
        cell_uvp_recovery_countdown=_u16(frame, 210),
        cell_ovp_recovery_countdown=_u16(frame, 212),
        errors=_decode_errors(frame),
        balancer_status=frame[172],
        switch_status_mask=frame[281],
        user_alarm=_u16(frame, 192),
        user_alarm_2=_u16(frame, 200),
        wire_resistance_warning=_u32(frame, 146),
        discharge_current_correction=_u16(frame, 220),
        charge_current_sensor_voltage=_u16(frame, 222) / 1000.0,
        discharge_current_sensor_voltage=_u16(frame, 224) / 1000.0,
        battery_voltage_correction=struct.unpack_from("<f", frame, 226)[0],
        battery_voltage_raw=_u16(frame, 234) / 100.0,
        device_time=raw_device_time + JK_TIME_EPOCH if raw_device_time else 0,
        detail_log_count=_u32(frame, 266),
        charge_status_time=_u16(frame, 278),
        charge_status=frame[280],
        cell_type=frame[275],
        frame_counter=frame[5],
    )


def _decode_errors(frame: bytes) -> tuple[int, ...]:
    """Return the set alarm bit numbers of a cell data frame."""
    mask = _u32(frame, 166)
    return tuple(bit for bit in range(32) if mask & (1 << bit))


# Chemistry of the cells as reported by the app.
CELL_TYPE_UNKNOWN: Final = "unknown"
CELL_TYPES: Final[dict[int, str]] = {
    0: "lto",
    1: "lipo",
    2: "liion",
    3: "lifepo4",
    4: "titanate",
}

ALARM_BITS: Final[dict[int, str]] = {
    0: "wire_resistance",
    1: "mosfet_overtemperature",
    2: "cell_count_mismatch",
    3: "current_sensor",
    4: "cell_overvoltage",
    5: "battery_overvoltage",
    6: "charge_overcurrent",
    7: "charge_short_circuit",
    8: "charge_overtemperature",
    9: "charge_undertemperature",
    10: "comm_error",
    11: "cell_undervoltage",
    12: "battery_undervoltage",
    13: "discharge_overcurrent",
    14: "discharge_short_circuit",
    15: "discharge_overtemperature",
    16: "charge_mosfet_failure",
    17: "discharge_mosfet_failure",
    18: "gps_disconnected",
    19: "change_password",
    20: "discharge_on_failed",
    21: "battery_overtemperature",
    22: "temperature_sensor",
    23: "limiter",
    24: "short_circuit_release",
    25: "discharge_overcurrent_2",
    26: "discharge_overcurrent_3",
    27: "discharge_undertemperature",
    28: "gps_locked",
}


@dataclass(slots=True, frozen=True)
class Settings:
    """Protection, control and balancing settings (frame type 0x01)."""

    smart_sleep_voltage: float = 0.0
    cell_undervoltage_protection: float = 0.0
    cell_undervoltage_recovery: float = 0.0
    cell_overvoltage_protection: float = 0.0
    cell_overvoltage_recovery: float = 0.0
    balance_trigger_voltage: float = 0.0
    cell_soc100_voltage: float = 0.0
    cell_soc0_voltage: float = 0.0
    cell_request_charge_voltage: float = 0.0
    cell_request_float_voltage: float = 0.0
    power_off_voltage: float = 0.0
    max_charge_current: float = 0.0
    charge_ocp_delay: int = 0
    charge_ocp_recovery_time: int = 0
    max_discharge_current: float = 0.0
    discharge_ocp_delay: int = 0
    discharge_ocp_recovery_time: int = 0
    short_circuit_protection_recovery_time: int = 0
    max_balance_current: float = 0.0
    charge_overtemperature_protection: float = 0.0
    charge_overtemperature_recovery: float = 0.0
    discharge_overtemperature_protection: float = 0.0
    discharge_overtemperature_recovery: float = 0.0
    charge_undertemperature_protection: float = 0.0
    charge_undertemperature_recovery: float = 0.0
    mosfet_overtemperature_protection: float = 0.0
    mosfet_overtemperature_recovery: float = 0.0
    cell_count: int = 0
    charging_switch: bool = True
    discharging_switch: bool = True
    balancer_switch: bool = True
    nominal_capacity: float = 0.0
    scp_delay: int = 0
    balancing_start_voltage: float = 0.0
    wire_resistances: tuple[float, ...] = ()
    device_address: int = 0
    discharge_precharge_time: int = 0
    controls: int = 0
    heating_switch: bool = False
    disable_temperature_sensors: bool = False
    gps_heartbeat: bool = False
    multiplexed_port_mode: int = 0
    display_always_on: bool = False
    special_charger: bool = False
    smart_sleep: bool = False
    disable_pcl_module: bool = False
    timed_stored_data: bool = False
    charging_float_mode: bool = False
    dry_contact_alarm_intermittent: bool = False
    discharge_ocp_ii: bool = False
    discharge_ocp_iii: bool = False
    gps_locked_charging: bool = False
    gps_locked_discharging: bool = False
    heating_start_temperature: int = 0
    heating_stop_temperature: int = 0
    smart_sleep_delay: int = 0
    data_field_enable_control: int = 0
    discharge_undertemperature_protection: int = 0
    discharge_undertemperature_recovery: int = 0
    raw: bytes = field(default=b"", repr=False)


def decode_settings(frame: bytes) -> Settings:
    """Decode a frame of type 0x01."""
    controls = _u16(frame, 282)
    return Settings(
        smart_sleep_voltage=_u32(frame, 6) / 1000.0,
        cell_undervoltage_protection=_u32(frame, 10) / 1000.0,
        cell_undervoltage_recovery=_u32(frame, 14) / 1000.0,
        cell_overvoltage_protection=_u32(frame, 18) / 1000.0,
        cell_overvoltage_recovery=_u32(frame, 22) / 1000.0,
        balance_trigger_voltage=_u32(frame, 26) / 1000.0,
        cell_soc100_voltage=_u32(frame, 30) / 1000.0,
        cell_soc0_voltage=_u32(frame, 34) / 1000.0,
        cell_request_charge_voltage=_u32(frame, 38) / 1000.0,
        cell_request_float_voltage=_u32(frame, 42) / 1000.0,
        power_off_voltage=_u32(frame, 46) / 1000.0,
        max_charge_current=_u32(frame, 50) / 1000.0,
        charge_ocp_delay=_u32(frame, 54),
        charge_ocp_recovery_time=_u32(frame, 58),
        max_discharge_current=_u32(frame, 62) / 1000.0,
        discharge_ocp_delay=_u32(frame, 66),
        discharge_ocp_recovery_time=_u32(frame, 70),
        short_circuit_protection_recovery_time=_u32(frame, 74),
        max_balance_current=_u32(frame, 78) / 1000.0,
        charge_overtemperature_protection=_i32(frame, 82) / 10.0,
        charge_overtemperature_recovery=_i32(frame, 86) / 10.0,
        discharge_overtemperature_protection=_i32(frame, 90) / 10.0,
        discharge_overtemperature_recovery=_i32(frame, 94) / 10.0,
        charge_undertemperature_protection=_i32(frame, 98) / 10.0,
        charge_undertemperature_recovery=_i32(frame, 102) / 10.0,
        mosfet_overtemperature_protection=_i32(frame, 106) / 10.0,
        mosfet_overtemperature_recovery=_i32(frame, 110) / 10.0,
        cell_count=_u32(frame, 114),
        charging_switch=bool(_u32(frame, 118)),
        discharging_switch=bool(_u32(frame, 122)),
        balancer_switch=bool(_u32(frame, 126)),
        nominal_capacity=_u32(frame, 130) / 1000.0,
        scp_delay=_u32(frame, 134),
        balancing_start_voltage=_u32(frame, 138) / 1000.0,
        wire_resistances=tuple(
            _u32(frame, 142 + index * 4) / 1000.0 for index in range(MAX_CELLS)
        ),
        device_address=_u32(frame, 270),
        discharge_precharge_time=_u32(frame, 274),
        controls=controls,
        heating_switch=bool(controls & 0x0001),
        disable_temperature_sensors=bool(controls & 0x0002),
        gps_heartbeat=bool(controls & 0x0004),
        multiplexed_port_mode=1 if controls & 0x0008 else 0,
        display_always_on=bool(controls & 0x0010),
        special_charger=bool(controls & 0x0020),
        smart_sleep=bool(controls & 0x0040),
        disable_pcl_module=bool(controls & 0x0080),
        timed_stored_data=bool(controls & 0x0100),
        charging_float_mode=bool(controls & 0x0200),
        dry_contact_alarm_intermittent=bool(controls & 0x0800),
        discharge_ocp_ii=bool(controls & 0x1000),
        discharge_ocp_iii=bool(controls & 0x2000),
        gps_locked_charging=bool(controls & 0x4000),
        gps_locked_discharging=bool(controls & 0x8000),
        heating_start_temperature=struct.unpack_from("<b", frame, 284)[0],
        heating_stop_temperature=struct.unpack_from("<b", frame, 285)[0],
        smart_sleep_delay=frame[286],
        data_field_enable_control=frame[287],
        discharge_undertemperature_protection=struct.unpack_from("<b", frame, 296)[0],
        discharge_undertemperature_recovery=struct.unpack_from("<b", frame, 297)[0],
    )


@dataclass(slots=True, frozen=True, repr=False)
class DeviceInfo:
    """Identification strings (frame type 0x03).

    The frame also carries the Bluetooth passcodes in clear text. They are
    deliberately not decoded and never logged.
    """

    model: str = ""
    hardware_version: str = ""
    software_version: str = ""
    name: str = ""
    manufacturing_date: str = ""
    serial_number: str = ""
    power_on_count: int = 0
    user_data: str = ""
    user_data_2: str = ""
    settings_password: str = field(default="", repr=False)
    supported_commands: int = 0
    has_clock: bool = False

    @property
    def supports_jk02_32s(self) -> bool:
        """Return True for models known to use the 32-cell layout."""
        return not self.model.upper().startswith(("JK-B2A16S", "JK-B5A24S"))

    @property
    def supported_commands_reported(self) -> bool:
        """Return True when the BMS sent a non-empty command bitmask."""
        return self.supported_commands != 0

    def supports_command(self, command: int) -> bool:
        """Return True if the command is supported (unknown counts as yes)."""
        if not self.supported_commands_reported:
            return True
        return bool(self.supported_commands & (1 << command))

    @property
    def supported_commands_hex(self) -> str:
        """Return the command bitmask as big-endian hex string like the app."""
        return f"0x{self.supported_commands:064X}"


def decode_device_info(frame: bytes) -> DeviceInfo:
    """Decode a frame of type 0x03."""
    return DeviceInfo(
        model=_text(frame, 6, 22),
        hardware_version=_text(frame, 22, 30),
        software_version=_text(frame, 30, 38),
        name=_text(frame, 46, 62),
        manufacturing_date=_text(frame, 78, 86),
        serial_number=_text(frame, 86, 102),
        power_on_count=_u32(frame, 42),
        user_data=_text(frame, 102, 118),
        user_data_2=_text(frame, 134, 150),
        settings_password=_text(frame, 118, 134),
        supported_commands=int.from_bytes(frame[150:182], "little"),
        has_clock=bool(frame[163] & 0x10),
    )


def decode_settings_password(frame: bytes) -> str | None:
    """Return the settings password from a device info frame.

    The password is verified by the app only, the frame carries it in clear
    text; the BMS never asks for it.
    """
    if len(frame) < 134 or frame_type(frame) != FRAME_DEVICE_INFO:
        return None
    return _text(frame, 118, 134) or None


def normalize_password(password: str | None) -> str | None:
    """Return a password that consists of digits only, else None."""
    if not password:
        return None
    digits = "".join(char for char in password if char.isdigit())
    return digits or None


def frame_type(frame: bytes) -> int:
    """Return the frame type byte."""
    return frame[4]


def find_acknowledgements(data: bytes | bytearray) -> tuple[tuple[int, int], ...]:
    """Return (status code, status) pairs of BMS acknowledgements in ``data``.

    The BMS answers every command with a 20 byte frame (register 0xC8) that
    carries a status in byte 6. The unicast frames share notifications with
    other bytes, so the whole notification has to be searched.
    """
    found: list[tuple[int, int]] = []
    start = 0
    while (index := bytes(data).find(COMMAND_HEADER, start)) >= 0:
        frame = data[index : index + COMMAND_LEN]
        if (
            len(frame) == COMMAND_LEN
            and frame[4] == ACK_READY
            and frame[5] == 1
            and checksum(frame[:19]) == frame[19]
        ):
            found.append((frame[6], frame[7]))
        start = index + 1
    return tuple(found)


def is_valid_frame(frame: bytes) -> bool:
    """Return True for a complete frame with a matching checksum."""
    return (
        len(frame) == FRAME_LEN
        and frame[:4] == FRAME_HEADER
        and checksum(frame[: FRAME_LEN - 1]) == frame[FRAME_LEN - 1]
    )


# --------------------------------------------------------------- settings ---
@dataclass(frozen=True, slots=True)
class SettingDefinition:
    """Describe one writable setting of the BMS."""

    key: str
    register: int
    field: str
    kind: str = "number"  # number | switch | select
    scale: float = 1.0
    signed: bool = False
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    unit: str | None = None
    options: tuple[str, ...] = ()


def _number(
    key: str,
    register: int,
    field: str,
    *,
    scale: float = 1.0,
    signed: bool = False,
    minimum: float = 0.0,
    maximum: float = 1_000_000.0,
    unit: str | None = None,
) -> SettingDefinition:
    step = scale if scale != 1.0 else 1.0
    return SettingDefinition(
        key=key,
        register=register,
        field=field,
        kind="number",
        scale=scale,
        signed=signed,
        minimum=minimum,
        maximum=maximum,
        step=step,
        unit=unit,
    )


def _switch(key: str, register: int, field: str) -> SettingDefinition:
    return SettingDefinition(key=key, register=register, field=field, kind="switch")


NUMBER_SETTINGS: Final[tuple[SettingDefinition, ...]] = (
    _number(
        "smart_sleep_voltage",
        REG_SMART_SLEEP_VOLTAGE,
        "smart_sleep_voltage",
        scale=0.001,
        maximum=100,
        unit="V",
    ),
    _number(
        "cell_undervoltage_protection",
        REG_CELL_UV_PROTECTION,
        "cell_undervoltage_protection",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_undervoltage_recovery",
        REG_CELL_UV_RECOVERY,
        "cell_undervoltage_recovery",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_overvoltage_protection",
        REG_CELL_OV_PROTECTION,
        "cell_overvoltage_protection",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_overvoltage_recovery",
        REG_CELL_OV_RECOVERY,
        "cell_overvoltage_recovery",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "balance_trigger_voltage",
        REG_BALANCE_TRIGGER_VOLTAGE,
        "balance_trigger_voltage",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_soc100_voltage",
        REG_SOC100_VOLTAGE,
        "cell_soc100_voltage",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_soc0_voltage",
        REG_SOC0_VOLTAGE,
        "cell_soc0_voltage",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_request_charge_voltage",
        REG_REQUEST_CHARGE_VOLTAGE,
        "cell_request_charge_voltage",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "cell_request_float_voltage",
        REG_REQUEST_FLOAT_VOLTAGE,
        "cell_request_float_voltage",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "power_off_voltage",
        REG_POWER_OFF_VOLTAGE,
        "power_off_voltage",
        scale=0.001,
        maximum=100,
        unit="V",
    ),
    _number(
        "max_charge_current",
        REG_MAX_CHARGE_CURRENT,
        "max_charge_current",
        scale=0.001,
        maximum=3000,
        unit="A",
    ),
    _number(
        "charge_ocp_delay",
        REG_CHARGE_OCP_DELAY,
        "charge_ocp_delay",
        maximum=86400,
        unit="s",
    ),
    _number(
        "charge_ocp_recovery_time",
        REG_CHARGE_OCP_RECOVERY,
        "charge_ocp_recovery_time",
        maximum=86400,
        unit="s",
    ),
    _number(
        "max_discharge_current",
        REG_MAX_DISCHARGE_CURRENT,
        "max_discharge_current",
        scale=0.001,
        maximum=3000,
        unit="A",
    ),
    _number(
        "discharge_ocp_delay",
        REG_DISCHARGE_OCP_DELAY,
        "discharge_ocp_delay",
        maximum=86400,
        unit="s",
    ),
    _number(
        "discharge_ocp_recovery_time",
        REG_DISCHARGE_OCP_RECOVERY,
        "discharge_ocp_recovery_time",
        maximum=86400,
        unit="s",
    ),
    _number(
        "short_circuit_protection_recovery_time",
        REG_SCP_RECOVERY,
        "short_circuit_protection_recovery_time",
        maximum=86400,
        unit="s",
    ),
    _number(
        "max_balance_current",
        REG_MAX_BALANCE_CURRENT,
        "max_balance_current",
        scale=0.001,
        maximum=100,
        unit="A",
    ),
    _number(
        "charge_overtemperature_protection",
        REG_CHARGE_OTP,
        "charge_overtemperature_protection",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "charge_overtemperature_recovery",
        REG_CHARGE_OTP_RECOVERY,
        "charge_overtemperature_recovery",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "discharge_overtemperature_protection",
        REG_DISCHARGE_OTP,
        "discharge_overtemperature_protection",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "discharge_overtemperature_recovery",
        REG_DISCHARGE_OTP_RECOVERY,
        "discharge_overtemperature_recovery",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "charge_undertemperature_protection",
        REG_CHARGE_UTP,
        "charge_undertemperature_protection",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "charge_undertemperature_recovery",
        REG_CHARGE_UTP_RECOVERY,
        "charge_undertemperature_recovery",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "mosfet_overtemperature_protection",
        REG_MOSFET_OTP,
        "mosfet_overtemperature_protection",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "mosfet_overtemperature_recovery",
        REG_MOSFET_OTP_RECOVERY,
        "mosfet_overtemperature_recovery",
        scale=0.1,
        signed=True,
        minimum=-100,
        maximum=200,
        unit="°C",
    ),
    _number(
        "cell_count",
        REG_CELL_COUNT,
        "cell_count",
        minimum=1,
        maximum=32,
    ),
    _number(
        "nominal_capacity_settings",
        REG_NOMINAL_CAPACITY,
        "nominal_capacity",
        scale=0.001,
        maximum=100000,
        unit="Ah",
    ),
    _number(
        "scp_delay",
        REG_SCP_DELAY,
        "scp_delay",
        maximum=4294967295,
        unit="µs",
    ),
    _number(
        "balancing_start_voltage",
        REG_BALANCING_START_VOLTAGE,
        "balancing_start_voltage",
        scale=0.001,
        maximum=10,
        unit="V",
    ),
    _number(
        "discharge_precharge_time",
        REG_PRECHARGE_TIME,
        "discharge_precharge_time",
        maximum=86400,
        unit="s",
    ),
    _number(
        "heating_start_temperature",
        REG_HEATING_START_TEMP,
        "heating_start_temperature",
        signed=True,
        minimum=-100,
        maximum=100,
        unit="°C",
    ),
    _number(
        "heating_stop_temperature",
        REG_HEATING_STOP_TEMP,
        "heating_stop_temperature",
        signed=True,
        minimum=-100,
        maximum=100,
        unit="°C",
    ),
    _number(
        "smart_sleep_delay",
        REG_SMART_SLEEP_DELAY,
        "smart_sleep_delay",
        maximum=86400,
        unit="s",
    ),
    _number(
        "discharge_undertemperature_protection",
        REG_DISCHARGE_UTP,
        "discharge_undertemperature_protection",
        signed=True,
        minimum=-100,
        maximum=100,
        unit="°C",
    ),
    _number(
        "discharge_undertemperature_recovery",
        REG_DISCHARGE_UTP_RECOVERY,
        "discharge_undertemperature_recovery",
        signed=True,
        minimum=-100,
        maximum=100,
        unit="°C",
    ),
)


SWITCH_SETTINGS: Final[tuple[SettingDefinition, ...]] = (
    _switch("charging_mosfet", REG_CHARGING_SWITCH, "charging_switch"),
    _switch("discharging_mosfet", REG_DISCHARGING_SWITCH, "discharging_switch"),
    _switch("balancer", REG_BALANCER_SWITCH, "balancer_switch"),
    _switch("heating_switch", REG_HEATING_SWITCH, "heating_switch"),
    _switch(
        "disable_temperature_sensors",
        REG_DISABLE_TEMPERATURE_SENSORS,
        "disable_temperature_sensors",
    ),
    _switch("gps_heartbeat", REG_GPS_HEARTBEAT, "gps_heartbeat"),
    _switch("display_always_on", REG_DISPLAY_ALWAYS_ON, "display_always_on"),
    _switch("special_charger", REG_SPECIAL_CHARGER, "special_charger"),
    _switch("smart_sleep", REG_SMART_SLEEP, "smart_sleep"),
    _switch("disable_pcl_module", REG_DISABLE_PCL_MODULE, "disable_pcl_module"),
    _switch("timed_stored_data", REG_TIMED_STORED_DATA, "timed_stored_data"),
    _switch("charging_float_mode", REG_CHARGING_FLOAT_MODE, "charging_float_mode"),
    _switch(
        "dry_contact_alarm_intermittent",
        REG_DRY_CONTACT_INTERMITTENT,
        "dry_contact_alarm_intermittent",
    ),
    _switch("discharge_ocp_ii", REG_DISCHARGE_OCP_II, "discharge_ocp_ii"),
    _switch("discharge_ocp_iii", REG_DISCHARGE_OCP_III, "discharge_ocp_iii"),
    _switch("gps_locked_charging", REG_GPS_LOCKED_CHARGING, "gps_locked_charging"),
    _switch(
        "gps_locked_discharging",
        REG_GPS_LOCKED_DISCHARGING,
        "gps_locked_discharging",
    ),
)


SELECT_SETTINGS: Final[tuple[SettingDefinition, ...]] = (
    SettingDefinition(
        key="multiplexed_port_mode",
        register=REG_PORT_MODE,
        field="multiplexed_port_mode",
        kind="select",
        options=("CAN", "RS485"),
    ),
)


WRITABLE_SETTINGS: Final[tuple[SettingDefinition, ...]] = (
    NUMBER_SETTINGS + SWITCH_SETTINGS + SELECT_SETTINGS
)
SETTINGS_BY_REGISTER: Final[dict[int, SettingDefinition]] = {
    definition.register: definition for definition in WRITABLE_SETTINGS
}


SettingValue = float | str | bool


def encode_setting_value(definition: SettingDefinition, value: SettingValue) -> int:
    """Return the raw 32 bit value the BMS expects for a setting."""
    if definition.kind == "switch":
        return 1 if value else 0
    if definition.kind == "select":
        if isinstance(value, str):
            return definition.options.index(value)
        return int(value)
    raw = float(value) / definition.scale
    return round(raw)


def setting_matches(
    definition: SettingDefinition,
    settings: Settings,
    target: SettingValue,
) -> bool:
    """Return True when the settings frame reports the requested value."""
    current = getattr(settings, definition.field)
    if definition.kind == "switch":
        return bool(current) is bool(target)
    if definition.kind == "select":
        wanted = (
            definition.options.index(target) if isinstance(target, str) else int(target)
        )
        return int(current) == wanted
    tolerance = max(abs(definition.scale) / 2.0, 1e-6)
    return abs(float(current) - float(target)) <= tolerance
