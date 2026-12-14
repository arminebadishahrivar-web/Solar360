"""Configuration, from environment variables. See .env.example."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _b(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ[name])
    except (KeyError, ValueError):
        return default


@dataclass
class Config:
    dsn: str = field(default_factory=lambda: os.environ.get(
        "SOLAR360_DSN", "postgresql://solar360:solar360@db:5432/solar360"))

    # Which sources to run. More than one can run at once; each writes rows
    # tagged with its own name, and the API prefers the finest available.
    sources: list[str] = field(default_factory=lambda: [
        s.strip() for s in os.environ.get("SOLAR360_SOURCES", "cloud").split(",")
        if s.strip()])

    # --- cloud
    growatt_user: str = field(default_factory=lambda: os.environ.get("GROWATT_USER", ""))
    growatt_pass: str = field(default_factory=lambda: os.environ.get("GROWATT_PASS", ""))
    plant_id: str = field(default_factory=lambda: os.environ.get("GROWATT_PLANT_ID", ""))
    storage_sn: str = field(default_factory=lambda: os.environ.get("GROWATT_STORAGE_SN", ""))
    cloud_interval_s: int = field(default_factory=lambda: _i("SOLAR360_CLOUD_INTERVAL", 300))
    # The plant's own timezone. The portal's day curves are indexed in local
    # time, so this is what turns slot numbers into correct timestamps.
    timezone: str = field(default_factory=lambda: os.environ.get(
        "SOLAR360_TZ", "UTC"))

    # --- modbus
    modbus_transport: str = field(default_factory=lambda: os.environ.get(
        "SOLAR360_MODBUS_TRANSPORT", "tcp"))
    modbus_host: str = field(default_factory=lambda: os.environ.get("SOLAR360_MODBUS_HOST", ""))
    modbus_port: int = field(default_factory=lambda: _i("SOLAR360_MODBUS_PORT", 502))
    modbus_device: str = field(default_factory=lambda: os.environ.get(
        "SOLAR360_MODBUS_DEVICE", "/dev/ttyUSB0"))
    modbus_baud: int = field(default_factory=lambda: _i("SOLAR360_MODBUS_BAUD", 9600))
    modbus_unit: int = field(default_factory=lambda: _i("SOLAR360_MODBUS_UNIT", 1))
    modbus_interval_s: float = field(default_factory=lambda: _f("SOLAR360_MODBUS_INTERVAL", 1.0))

    # --- grott / mqtt
    mqtt_host: str = field(default_factory=lambda: os.environ.get("SOLAR360_MQTT_HOST", "mqtt"))
    mqtt_port: int = field(default_factory=lambda: _i("SOLAR360_MQTT_PORT", 1883))
    mqtt_topic: str = field(default_factory=lambda: os.environ.get(
        "SOLAR360_MQTT_TOPIC", "energy/growatt"))
    mqtt_user: str = field(default_factory=lambda: os.environ.get("SOLAR360_MQTT_USER", ""))
    mqtt_pass: str = field(default_factory=lambda: os.environ.get("SOLAR360_MQTT_PASS", ""))

    # --- battery / analysis constants, from the physical install
    bank_nominal_v: float = field(default_factory=lambda: _f("SOLAR360_BANK_V", 48.0))
    bank_ah: float = field(default_factory=lambda: _f("SOLAR360_BANK_AH", 60.0))
    array_wp: float = field(default_factory=lambda: _f("SOLAR360_ARRAY_WP", 2400.0))
    cells_series: int = field(default_factory=lambda: _i("SOLAR360_CELLS_SERIES", 4))

    # Writing to the inverter needs BOTH the master switch and the specific
    # program named in the allowlist. Two gates rather than one, because a
    # wrong holding-register address does not fail cleanly -- it writes a
    # valid number into a different parameter, and the neighbours here
    # include the low-voltage cutoff that protects the batteries during an
    # outage. An accidental `SOLAR360_ALLOW_WRITE=true` should not by itself
    # make every register writable.
    allow_write: bool = field(default_factory=lambda: _b("SOLAR360_ALLOW_WRITE", False))
    write_allow: list[str] = field(default_factory=lambda: [
        s.strip() for s in os.environ.get("SOLAR360_WRITE_ALLOW", "").split(",")
        if s.strip()])

    def may_write(self, program: str) -> bool:
        """True only if writing is enabled AND this program is allowlisted."""
        return self.allow_write and program in self.write_allow

    def __post_init__(self) -> None:
        if "cloud" in self.sources and not (self.growatt_user and self.growatt_pass):
            raise SystemExit(
                "cloud source selected but GROWATT_USER / GROWATT_PASS are unset. "
                "Set them in .env, or change SOLAR360_SOURCES.")
        if "modbus" in self.sources and self.modbus_transport == "tcp" \
                and not self.modbus_host:
            raise SystemExit(
                "modbus/tcp selected but SOLAR360_MODBUS_HOST is unset -- this "
                "should be the IP of the RS485 bridge at the inverter.")
