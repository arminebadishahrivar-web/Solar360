"""Growatt web-portal source.

This is the fallback that needs no hardware. It talks to the same endpoints
the Growatt web portal uses for its own charts, which is the only route that
returns real 5-minute curves for an SPF inverter -- the documented v1 Open API
returns plant-level channels that are flat zero on this model, because an SPF
reports through the storage device rather than the plant.

Ceiling: 5 minutes. The datalogger uploads on its own schedule and the server
buckets to 288 points a day. No amount of polling improves it. For anything
faster the Modbus source is the answer.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
from typing import AsyncIterator

import httpx

try:
    from zoneinfo import ZoneInfo
except ImportError:                                   # pragma: no cover
    ZoneInfo = None                                   # type: ignore

from .base import Sample, Source

log = logging.getLogger("solar360.cloud")

BASE = "https://server.growatt.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Portal channel -> Sample field. Only channels that actually return data on
# an SPF are listed; the rest come back as flat zeros and are not worth the
# round trip.
CHANNELS: dict[str, str] = {
    "vBat":         "bat_v",
    "capacity":     "soc",
    "pBat":         "bat_w",
    "ppv":          "pv_w",
    "outPutPower":  "load_w",
    "vBus":         "bus_v",
    "loadPercent":  "load_pct",
    # Measured grid input power. Worth the extra request: deriving grid from
    # load - solar - battery is wrong twice over. In line mode the grid
    # carries the WHOLE load while solar only charges the battery, so
    # subtracting solar understates grid by that amount; and the derivation
    # ignores inverter conversion losses. Measured against the portal the
    # derived figure ran 20-100 W low, and went negative in battery mode
    # where the true value is zero.
    "pAcInPut":     "grid_w",
    # Measured AC charging power, rather than inferring it from charge
    # current times battery voltage.
    "pAcCharge":    "ac_chg_w",
}

# Deliberately not mapped: the portal's `outPutVolt` is the inverter's OUTPUT
# voltage, not the grid voltage, and `vAcInput` is not a valid channel name
# at all -- including it makes the endpoint return an error page instead of
# JSON, which poisons every other channel in the same request. There is no
# grid-voltage channel on this model, which is why outage detection still
# needs the Modbus source.


class CloudSource(Source):
    name = "cloud"

    def __init__(self, user: str, password: str, plant_id: str,
                 storage_sn: str, interval_s: int = 300,
                 tz: str = "UTC"):
        self.user = user
        self.password = password
        self.plant_id = plant_id
        self.sn = storage_sn
        self.interval_s = interval_s
        # The portal indexes each day's 288 slots in the PLANT's local time,
        # not UTC. Labelling slot 193 as 16:05 UTC and then letting a browser
        # in the same place render it shifts every reading by the offset --
        # a sample taken at 16:05 shows up as 19:35. The timezone has to be
        # applied here, at the point the index becomes a timestamp.
        self.tz = ZoneInfo(tz) if (ZoneInfo and tz) else dt.timezone.utc
        self._client: httpx.AsyncClient | None = None

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=BASE, timeout=40.0, follow_redirects=True,
            headers={
                "User-Agent": UA,
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Origin": BASE,
                "Referer": BASE + "/index",
            })
        await self._login()

    async def stop(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _login(self) -> None:
        assert self._client
        r = await self._client.post("/login", data={
            "account": self.user, "password": self.password,
            "validateCode": "", "isReadPact": "0"})
        if '"result":1' not in r.text:
            raise RuntimeError("Growatt login rejected -- check credentials")
        await self._client.get("/index")
        log.info("cloud: logged in as %s", self.user)

    # ----------------------------------------------------------------- fetch
    async def fetch_day(self, day: dt.date) -> list[Sample]:
        """One day of 5-minute curves, as Samples.

        The portal is asked for at most four channels per request: it returns
        a non-JSON error page when given too many at once, and one bad channel
        name poisons the whole batch rather than being skipped.
        """
        assert self._client
        names = list(CHANNELS)
        cols: dict[str, list[float | None]] = {}

        for i in range(0, len(names), 4):
            group = names[i:i + 4]
            entries = [{"type": "storage", "sn": self.sn, "params": p} for p in group]
            try:
                r = await self._client.post(
                    "/energy/compare/getDevicesDayChart",
                    data={"plantId": self.plant_id,
                          "date": day.strftime("%Y-%m-%d"),
                          "jsonData": json.dumps(entries)})
                js = r.json()
            except Exception as exc:
                log.warning("cloud: channel group %s failed: %s", group, exc)
                await asyncio.sleep(0.6)
                continue

            for blk in (js.get("obj") or []):
                for key, vals in (blk.get("datas") or {}).items():
                    if key in CHANNELS and isinstance(vals, list) and len(vals) >= 20:
                        cols[key] = [_num(v) for v in vals]
            await asyncio.sleep(0.6)

        if not cols:
            return []

        n = max(len(v) for v in cols.values())
        midnight = dt.datetime.combine(day, dt.time(), tzinfo=self.tz)
        out: list[Sample] = []
        for j in range(n):
            s = Sample(ts=midnight + dt.timedelta(minutes=round(j * 1440 / n)),
                       source=self.name)
            for key, field in CHANNELS.items():
                series = cols.get(key)
                val = series[j] if series and j < len(series) else None
                if val is not None:
                    setattr(s, field, val)
            # Drop a row only when NOTHING was measured. Do not test battery
            # voltage for this: an inverter that ran for months before a
            # battery was fitted reports vBat as flat zero while producing
            # perfectly good solar and load data, and using vBat as the
            # liveness test silently discards that entire history.
            measured = [v for v in (s.pv_w, s.load_w, s.bat_v, s.soc, s.load_pct)
                        if v is not None]
            if not measured or not any(v for v in measured):
                continue
            # A zero battery voltage means "no battery", not "0 V battery".
            # Storing it would drag every voltage average down.
            if s.bat_v is not None and s.bat_v < 1:
                s.bat_v = None
                s.soc = None
                s.bat_w = None
            out.append(s.derive())
        return out

    # ---------------------------------------------------------------- stream
    def stream(self) -> AsyncIterator[Sample]:
        return self._stream()

    async def _stream(self) -> AsyncIterator[Sample]:
        """Re-fetch today on each tick and emit every row.

        The portal backfills the current day as it goes, so re-polling the
        same day is how new points arrive. Every row is emitted, not just
        the ones not seen before: storage upserts on (ts, source), so
        re-sending is free and idempotent.

        An in-memory "already sent" set was the obvious optimisation and it
        was a trap. It made the collector unable to recover from the database
        losing rows -- after a TRUNCATE, or a restored backup, or a dropped
        chunk, the process would refuse to rewrite anything it had sent
        earlier in its own lifetime, and the day would stay permanently
        incomplete until the container happened to restart. Re-sending 288
        small rows every five minutes costs nothing by comparison.
        """
        while True:
            try:
                today = dt.datetime.now(self.tz).date()
                for s in await self.fetch_day(today):
                    yield s
            except Exception as exc:
                log.warning("cloud: poll failed (%s); retrying", exc)
                try:
                    await self._login()
                except Exception:
                    pass
            await asyncio.sleep(self.interval_s)


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f
