"""grott source -- local data without touching the inverter.

grott sits between your ShineWiFi datalogger and Growatt's servers: you point
the datalogger at your own machine, grott decodes the upload, publishes it to
MQTT, and forwards the original packet on so the Growatt app keeps working.

Rate: whatever the datalogger uploads at, normally 5 minutes. grott does not
make the data faster, it makes it local and removes the portal login from the
path. Worth running as a parallel source; not a substitute for Modbus.

Note on the ShineWiFi-F Pro specifically: users with this exact datalogger
have reported being unable to get it to accept a redirected server IP. If the
probe in tools/probe_datalogger.py cannot redirect it, this source stays off
and nothing else is affected.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
from typing import AsyncIterator

import paho.mqtt.client as mqtt

from .base import Sample, Source

log = logging.getLogger("solar360.grott")

# grott's JSON keys for an SPF inverter -> Sample fields.
FIELDS: dict[str, tuple[str, float]] = {
    "pvpowerin":    ("pv_w",     0.1),
    "pv1watt":      ("pv1_w",    0.1),
    "pv2watt":      ("pv2_w",    0.1),
    "pv1voltage":   ("pv1_v",    0.1),
    "pv2voltage":   ("pv2_v",    0.1),
    "outputpower":  ("load_w",   0.1),
    "outputva":     ("load_va",  0.1),
    "vbat":         ("bat_v",    0.01),
    "SOC":          ("soc",      1.0),
    "acchargepower": ("ac_chg_w", 0.1),
    "gridvoltage":  ("grid_v",   0.1),
    "invtemp":      ("inv_temp", 0.1),
    "loadpercent":  ("load_pct", 0.1),
    "dischargepower": ("_dis_w", 0.1),
    "chargepower":  ("_chg_w",   0.1),
}


class GrottSource(Source):
    name = "grott"

    def __init__(self, host: str = "localhost", port: int = 1883,
                 topic: str = "energy/growatt",
                 username: str = "", password: str = ""):
        self.host, self.port, self.topic = host, port, topic
        self.username, self.password = username, password
        self._queue: asyncio.Queue[Sample] = asyncio.Queue(maxsize=512)
        self._client: mqtt.Client | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if self.username:
            c.username_pw_set(self.username, self.password)
        c.on_connect = self._on_connect
        c.on_message = self._on_message
        c.connect_async(self.host, self.port, keepalive=60)
        c.loop_start()
        self._client = c
        log.info("grott: subscribing to %s on %s:%d", self.topic, self.host, self.port)

    async def stop(self) -> None:
        if self._client:
            self._client.loop_stop()
            self._client.disconnect()
            self._client = None

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        client.subscribe(self.topic)

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode())
        except Exception:
            return
        values = payload.get("values") or payload
        s = Sample(ts=dt.datetime.now(dt.timezone.utc), source=self.name)
        dis_w = chg_w = None
        for key, (field, scale) in FIELDS.items():
            if key not in values:
                continue
            try:
                val = float(values[key]) * scale
            except (TypeError, ValueError):
                continue
            if field == "_dis_w":
                dis_w = val
            elif field == "_chg_w":
                chg_w = val
            else:
                setattr(s, field, val)
        if dis_w is not None or chg_w is not None:
            s.bat_w = (dis_w or 0.0) - (chg_w or 0.0)
        if not s.bat_v:
            return
        s.derive()
        if self._loop:
            self._loop.call_soon_threadsafe(self._offer, s)

    def _offer(self, s: Sample) -> None:
        try:
            self._queue.put_nowait(s)
        except asyncio.QueueFull:
            log.warning("grott: queue full, dropping sample")

    def stream(self) -> AsyncIterator[Sample]:
        return self._stream()

    async def _stream(self) -> AsyncIterator[Sample]:
        while True:
            yield await self._queue.get()
