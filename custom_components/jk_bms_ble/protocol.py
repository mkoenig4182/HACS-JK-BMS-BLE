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

# Holding registers for the switches (JK02_32S layout).
REG_CHARGING_SWITCH: Final = 0x1D
REG_DISCHARGING_SWITCH: Final = 0x1E
REG_BALANCER_SWITCH: Final = 0x1F

MAX_CELLS: Final = 32
KEEPALIVE: Final = b"AT\r\n"
# The BMS sends this frame once it is awake (attached to a reply in v19.05).
READY_FRAME: Final = COMMAND_HEADER + bytes((0xC8, 0x01, 0x01)) + bytes(12) + b"\x44"
# The BMS reports -2000 for a temperature sensor that is not connected.
TEMPERATURE_NOT_CONNECTED: Final = -200.0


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
        # Keepalives ("AT\r\n") and the ready frame are no measurements.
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
    average_cell_voltage: float = 0.0
    delta_cell_voltage: float = 0.0
    max_voltage_cell: int = 0
    min_voltage_cell: int = 0
    mosfet_temperature: float | None = None
    temperature_1: float | None = None
    temperature_2: float | None = None
    total_voltage: float = 0.0
    power: float = 0.0
    current: float = 0.0
    balance_current: float = 0.0
    balancing: bool = False
    state_of_charge: int = 0
    capacity_remaining: float = 0.0
    nominal_capacity: float = 0.0
    cycle_count: int = 0
    total_charging_cycle_capacity: float = 0.0
    state_of_health: int = 0
    total_runtime: int = 0
    charging_mosfet: bool = True
    discharging_mosfet: bool = True
    errors: tuple[int, ...] = ()
    balancer_status: int = 0
    heater: bool = False
    charge_status: int = 0
    cell_type: int = 0
    frame_counter: int = 0
    raw: bytes = field(default=b"", repr=False)

    @property
    def charging(self) -> bool:
        """Return True while the battery is being charged."""
        return self.current > 0.05

    @property
    def discharging(self) -> bool:
        """Return True while the battery is being discharged."""
        return self.current < -0.05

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
    return CellData(
        cell_voltages=tuple(round(value, 3) for value in voltages),
        cell_resistances=tuple(round(value, 4) for value in resistances),
        average_cell_voltage=_u16(frame, 74) / 1000.0,
        delta_cell_voltage=_u16(frame, 76) / 1000.0,
        max_voltage_cell=frame[78] + 1,
        min_voltage_cell=frame[79] + 1,
        mosfet_temperature=_temperature(_i16(frame, 144)),
        temperature_1=_temperature(_i16(frame, 162)),
        temperature_2=_temperature(_i16(frame, 164)),
        total_voltage=_u32(frame, 150) / 1000.0,
        power=round(power, 3),
        current=round(current, 3),
        balance_current=_i16(frame, 170) / 1000.0,
        balancing=frame[172] != 0,
        balancer_status=frame[172],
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
        charge_status=frame[280],
        cell_type=frame[275],
        errors=_decode_errors(frame),
        frame_counter=frame[5],
    )


def _decode_errors(frame: bytes) -> tuple[int, ...]:
    """Return the set alarm bit numbers of a cell data frame."""
    mask = _u32(frame, 166)
    return tuple(bit for bit in range(32) if mask & (1 << bit))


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
    """Protection and balancing settings (frame type 0x01)."""

    cell_undervoltage_protection: float = 0.0
    cell_overvoltage_protection: float = 0.0
    max_charge_current: float = 0.0
    max_discharge_current: float = 0.0
    cell_count: int = 0
    charging_switch: bool = True
    discharging_switch: bool = True
    balancer_switch: bool = True
    nominal_capacity: float = 0.0
    raw: bytes = field(default=b"", repr=False)


def decode_settings(frame: bytes) -> Settings:
    """Decode a frame of type 0x01."""
    return Settings(
        cell_undervoltage_protection=_u32(frame, 10) / 1000.0,
        cell_overvoltage_protection=_u32(frame, 18) / 1000.0,
        max_charge_current=_u32(frame, 50) / 1000.0,
        max_discharge_current=_u32(frame, 62) / 1000.0,
        cell_count=_u32(frame, 114),
        charging_switch=bool(_u32(frame, 118)),
        discharging_switch=bool(_u32(frame, 122)),
        balancer_switch=bool(_u32(frame, 126)),
        nominal_capacity=_u32(frame, 130) / 1000.0,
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
    settings_password: str = field(default="", repr=False)

    @property
    def supports_jk02_32s(self) -> bool:
        """Return True for models known to use the 32-cell layout."""
        return not self.model.upper().startswith(("JK-B2A16S", "JK-B5A24S"))


def decode_device_info(frame: bytes) -> DeviceInfo:
    """Decode a frame of type 0x03."""
    return DeviceInfo(
        model=_text(frame, 6, 22),
        hardware_version=_text(frame, 22, 30),
        software_version=_text(frame, 30, 38),
        name=_text(frame, 46, 62),
        manufacturing_date=_text(frame, 78, 86),
        serial_number=_text(frame, 86, 102),
        settings_password=_text(frame, 118, 134),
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
