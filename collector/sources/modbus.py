"""Modbus source -- the one that gives real resolution.

Works over either transport:
  * serial   -- USB-B cable or a USB/RS485 dongle plugged into the server
  * tcp      -- an RS485-to-WiFi/Ethernet bridge sitting at the inverter
                (ESP32, EW11, Waveshare, NA611-SA ...), which is how you get
                1 Hz data without running a cable between floors

Transport is the only difference; the register decoding is identical.

Two things this gives that the cloud API cannot:
  * grid power measured directly (register 36) instead of reconstructed
  * battery current at 0.1 A (registers 83/84), which is what makes the
    automatic internal-resistance extraction work
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import AsyncIterator

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient

from .base import Sample, Source
from ..registers import INPUT, INPUT_HIGH, PROGRAM_CANDIDATES, Reg, decode

log = logging.getLogger("solar360.modbus")


def _span(regs: tuple[Reg, ...]) -> tuple[int, int]:
    lo = min(r.addr for r in regs)
    hi = max(r.addr + r.words for r in regs)
    return lo, hi - lo


class ModbusSource(Source):
    name = "modbus"

    def __init__(self, transport: str = "tcp", host: str = "", port: int = 502,
                 device: str = "/dev/ttyUSB0", baudrate: int = 9600,
                 unit: int = 1, interval_s: float = 1.0):
        self.transport = transport
        self.host, self.port = host, port
        self.device, self.baudrate = device, baudrate
        self.unit = unit
        self.interval_s = interval_s
        self._client = None
        self._verified_programs: dict[str, Reg] = {}

    async def start(self) -> None:
        if self.transport == "serial":
            self._client = AsyncModbusSerialClient(
                port=self.device, baudrate=self.baudrate,
                bytesize=8, parity="N", stopbits=1, timeout=1.0)
        else:
            self._client = AsyncModbusTcpClient(
                host=self.host, port=self.port, timeout=3.0)
        await self._client.connect()
        if not self._client.connected:
            raise RuntimeError(
                f"Modbus {self.transport} connection failed "
                f"({self.host or self.device}). Check wiring: RJ45 pin 1 = "
                f"RS485B, pin 2 = RS485A on the RS485 expansion port, 9600 8N1.")
        log.info("modbus: connected via %s", self.transport)

    async def stop(self) -> None:
        if self._client:
            self._client.close()
            self._client = None

    # ------------------------------------------------------------------ read
    async def _read_block(self, regs: tuple[Reg, ...]) -> dict[str, float | None]:
        start, count = _span(regs)
        rr = await self._client.read_input_registers(
            address=start, count=count, slave=self.unit)
        if rr.isError():
            raise IOError(f"read_input_registers({start},{count}) -> {rr}")
        words = rr.registers
        out: dict[str, float | None] = {}
        for r in regs:
            i = r.addr - start
            out[r.name] = decode(words[i:i + r.words], r)
        return out

    async def read_once(self) -> Sample:
        vals = await self._read_block(INPUT)
        vals |= await self._read_block(INPUT_HIGH)

        s = Sample(ts=dt.datetime.now(dt.timezone.utc), source=self.name)
        s.pv1_v = vals.get("pv1_v")
        s.pv2_v = vals.get("pv2_v")
        s.pv1_w = vals.get("pv1_w")
        s.pv2_w = vals.get("pv2_w")
        s.load_w = vals.get("load_w")
        s.load_va = vals.get("load_va")
        s.load_pct = vals.get("load_pct")
        s.grid_w = vals.get("grid_w")
        s.grid_v = vals.get("grid_v")
        s.ac_chg_w = vals.get("ac_chg_w")
        s.bat_v = vals.get("bat_v")
        s.bat_w = vals.get("bat_w")
        s.bat_chg_a = vals.get("bat_chg_a")
        s.bat_dis_a = vals.get("bat_dis_a")
        s.soc = vals.get("soc")
        s.inv_temp = vals.get("inv_temp")
        s.dcdc_temp = vals.get("dcdc_temp")
        st = vals.get("status")
        s.status = int(st) if st is not None else None
        return s.derive()

    def stream(self) -> AsyncIterator[Sample]:
        return self._stream()

    async def _stream(self) -> AsyncIterator[Sample]:
        backoff = 1.0
        while True:
            try:
                yield await self.read_once()
                backoff = 1.0
                await asyncio.sleep(self.interval_s)
            except Exception as exc:
                log.warning("modbus: read failed (%s); reconnecting in %.0fs",
                            exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
                try:
                    await self.stop()
                    await self.start()
                except Exception:
                    pass

    # -------------------------------------------------------------- settings
    async def read_settings(self) -> dict[str, float]:
        """Read back the inverter's program values.

        Program register addresses move between firmware builds, so each one
        is treated as unverified until tools/probe_write.py confirms it reads
        back what the front panel shows. Unverified programs are reported with
        a null value rather than a guess.
        """
        out: dict[str, float] = {}
        for key, reg in PROGRAM_CANDIDATES.items():
            try:
                rr = await self._client.read_holding_registers(
                    address=reg.addr, count=reg.words, slave=self.unit)
                if rr.isError():
                    continue
                val = decode(rr.registers, reg)
                if val is not None:
                    out[key] = val
            except Exception:
                continue
        return out
