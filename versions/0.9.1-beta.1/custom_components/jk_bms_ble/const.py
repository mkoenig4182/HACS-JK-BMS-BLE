"""Constants for the JK-BMS BLE integration."""

from __future__ import annotations

import re
from typing import Final

DOMAIN: Final = "jk_bms_ble"
SERVICE_SYNC_CLOCK: Final = "sync_clock"

CONF_MODE: Final = "mode"
CONF_PASSWORD: Final = "password"
CONF_ADAPTER: Final = "adapter"
CONF_INTERVAL: Final = "interval"
CONF_UPDATE_INTERVAL: Final = "update_interval"
CONF_ADDRESS: Final = "address"
CONF_NAME: Final = "name"
CONF_MARK_OFFLINE: Final = "mark_offline"
CONF_OFFLINE_AFTER: Final = "offline_after"
# Entity view: "default" shows the usual measurements, "expert" everything
# that is not a raw value. Groups can be added to the default view.
CONF_ENTITY_MODE: Final = "entity_mode"
CONF_ENTITY_GROUPS: Final = "entity_groups"
# Entity keys the user enabled by hand although the view hides them.
CONF_ENTITY_ENABLED: Final = "entity_enabled"
# Entity keys the user disabled by hand although the view shows them.
CONF_ENTITY_HIDDEN: Final = "entity_hidden"
DEFAULT_ENTITY_MODE: Final = "default"

MODE_PERSISTENT: Final = "persistent"
MODE_INTERVAL: Final = "interval"

DEFAULT_MODE: Final = MODE_PERSISTENT
DEFAULT_INTERVAL: Final = 60
MIN_INTERVAL: Final = 10
MAX_INTERVAL: Final = 3600

# How often the measurements reach Home Assistant. The BMS pushes about one
# frame per second; a larger value keeps the recorder quiet (0 = every frame).
DEFAULT_UPDATE_INTERVAL: Final = 0
MIN_UPDATE_INTERVAL: Final = 0
MAX_UPDATE_INTERVAL: Final = 3600

# Availability: mark the entities unavailable without data.
DEFAULT_MARK_OFFLINE: Final = True
DEFAULT_OFFLINE_AFTER: Final = 5
MIN_OFFLINE_AFTER: Final = 1
MAX_OFFLINE_AFTER: Final = 120

# Energy counters: power is integrated over the frame times. Frames further
# apart than this (link down) are ignored instead of adding a huge jump.
ENERGY_MAX_GAP: Final = 120.0
# Pending counter changes are written to disk at most this often.
ENERGY_SAVE_DELAY: Final = 60

# Connection handling.
CONNECT_TIMEOUT: Final = 25.0
HANDSHAKE_TIMEOUT: Final = 20.0
# Without a valid frame for this long the link is considered dead.
STALE_TIMEOUT_PERSISTENT: Final = 90.0
STALE_TIMEOUT_INTERVAL: Final = 45.0
RETRY_DELAY: Final = 15.0
MAX_RETRY_DELAY: Final = 300.0
# After this many failed links the integration stops connecting until it is
# reloaded (options changed, Home Assistant restarted): every attempt makes the
# BMS beep.
MAX_CONNECT_ATTEMPTS: Final = 5
# A write is confirmed by the next settings frame.
WRITE_CONFIRM_TIMEOUT: Final = 20.0
# Pause between the switch write and the read request (batmon uses 1 s).
WRITE_READBACK_DELAY: Final = 1.0
# Unconfirmed writes are repeated once, never blindly many times.
WRITE_ATTEMPTS: Final = 2
# A settings write during an answer to a data query is dropped by the BMS.
WRITE_SETTLE: Final = 1.0
# Without an acknowledgement of the first command the BMS/app pair is stuck.
GREETING_TIMEOUT: Final = 5.0
# Extra time to read the password from the identification frame.
PASSWORD_CHECK_TIMEOUT: Final = 20.0

MANUFACTURER: Final = "JK BMS (Jikong)"
# Advertised names of JK BMS units: older ones start with "JK_" ("JK_B2A8S20P"),
# newer firmware advertises the serial number ("411122C1369"). The BMS is
# recognised by the name pattern or by its service/ manufacturer id.
MANUFACTURER_KEYS: Final = ("JK_", "JK-")
# Manufacturer id in the advertisement of a JK BMS (0x2917 little endian).
JK_MANUFACTURER_ID: Final = 0x2917
# The serial number in the advertised name: 8 digits and 4 characters
# ("411122C1369").
JK_SERIAL_NAME: Final = re.compile(r"^[0-9]{6}[A-Z0-9]{1,6}$")
