"""Detectors that run on the live sample stream.

Three things are only visible as they happen, not in a nightly batch:

  * internal resistance -- needs the voltage response to a load step, within
    a second or two of the step. On 5-minute data the step is averaged away.
  * outages -- need the start and end instants.
  * alerts -- are worth raising when they occur, not the next morning.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

from .sources.base import Sample
from .store import Store

log = logging.getLogger("solar360.detect")


# --------------------------------------------------------------- resistance
class ResistanceDetector:
    """Extract bank internal resistance from load steps.

    When the house load jumps, the battery current jumps with it, and the
    terminal voltage drops by I*R almost instantly. Comparing two consecutive
    samples across such a step gives

        R = -(V2 - V1) / (I2 - I1)

    Two conditions make a measurement trustworthy, and both are checked:

      * the samples must be close together. Surface charge starts collapsing
        within seconds, and that collapse looks exactly like resistance. Above
        `max_gap_s` the reading is thrown away rather than recorded wrong.
      * the step must be large enough that measurement noise on a 0.01 V
        reading does not dominate.

    This is the measurement that cannot be taken by hand reliably, because it
    needs a reading within a couple of seconds of the step. At 1 Hz it happens
    by itself every time a pump or a heater starts.
    """

    def __init__(self, store: Store, min_step_a: float = 5.0,
                 max_gap_s: float = 3.0, min_dv: float = 0.05):
        self.store = store
        self.min_step_a = min_step_a
        self.max_gap_s = max_gap_s
        self.min_dv = min_dv
        self._prev: Sample | None = None

    @staticmethod
    def _current(s: Sample) -> float | None:
        if s.bat_dis_a is not None or s.bat_chg_a is not None:
            return (s.bat_dis_a or 0.0) - (s.bat_chg_a or 0.0)
        if s.bat_w is not None and s.bat_v:
            return s.bat_w / s.bat_v
        return None

    async def feed(self, s: Sample) -> None:
        prev, self._prev = self._prev, s
        if prev is None or prev.bat_v is None or s.bat_v is None:
            return

        gap = (s.ts - prev.ts).total_seconds()
        if not (0 < gap <= self.max_gap_s):
            return                      # too far apart to separate IR from drift

        i1, i2 = self._current(prev), self._current(s)
        if i1 is None or i2 is None:
            return

        di = i2 - i1
        dv = s.bat_v - prev.bat_v
        if abs(di) < self.min_step_a or abs(dv) < self.min_dv:
            return
        if dv * di > 0:
            return                      # voltage rose with current: not IR

        r_ohm = -dv / di
        if not (0.005 <= r_ohm <= 0.300):
            return                      # outside anything physical for this bank

        # Bigger steps and shorter gaps give cleaner numbers.
        quality = min(1.0, abs(di) / 25.0) * min(1.0, self.max_gap_s / max(gap, 0.5))
        await self.store.save_resistance(
            ts=s.ts, delta_w=(s.load_w or 0) - (prev.load_w or 0),
            delta_v=dv, delta_a=di, r_mohm=r_ohm * 1000.0,
            soc=s.soc, bat_v=s.bat_v, quality=round(quality, 3))


# ------------------------------------------------------------------ outages
class OutageDetector:
    """Track grid presence.

    Needs a real grid-voltage reading, which only the Modbus source has. On
    the cloud source grid voltage is not published at all, and the bus-voltage
    proxy is unreliable in daylight because PV lifts the bus -- so rather than
    log false outages, this detector stays idle.
    """

    def __init__(self, store: Store, threshold_v: float = 50.0,
                 min_duration_s: float = 30.0):
        self.store = store
        self.threshold_v = threshold_v
        self.min_duration_s = min_duration_s
        self._out_since: dt.datetime | None = None
        self._acc = _OutageAccumulator()

    async def feed(self, s: Sample) -> None:
        if s.grid_v is None:
            return                      # source cannot see the grid; stay quiet

        down = s.grid_v < self.threshold_v
        if down and self._out_since is None:
            self._out_since = s.ts
            self._acc = _OutageAccumulator()
            self._acc.add(s, 0.0)
            await self.store.open_outage(s.ts, s.soc)
            await self.store.raise_alert(
                "warn", "grid_down", "Grid lost -- running on battery and solar",
                value=s.grid_v, threshold=self.threshold_v, dedupe_minutes=5)
        elif down:
            self._acc.add(s, self._acc.gap(s))
        elif self._out_since is not None:
            duration = (s.ts - self._out_since).total_seconds()
            if duration >= self.min_duration_s:
                await self.store.close_outage(
                    started=self._out_since, ended=s.ts,
                    bat_wh=self._acc.bat_wh, pv_wh=self._acc.pv_wh,
                    bat_v_min=self._acc.bat_v_min, soc_end=s.soc,
                    load_max=self._acc.load_max)
                log.info("outage of %.0f s ended; battery supplied %.0f Wh",
                         duration, self._acc.bat_wh)
            self._out_since = None


@dataclass
class _OutageAccumulator:
    bat_wh: float = 0.0
    pv_wh: float = 0.0
    bat_v_min: float | None = None
    load_max: float | None = None
    _last_ts: dt.datetime | None = None

    def gap(self, s: Sample) -> float:
        return (s.ts - self._last_ts).total_seconds() if self._last_ts else 0.0

    def add(self, s: Sample, gap_s: float) -> None:
        h = max(gap_s, 0.0) / 3600.0
        if s.bat_w and s.bat_w > 0:
            self.bat_wh += s.bat_w * h
        if s.pv_w:
            self.pv_wh += s.pv_w * h
        if s.bat_v is not None:
            self.bat_v_min = s.bat_v if self.bat_v_min is None else min(self.bat_v_min, s.bat_v)
        if s.load_w is not None:
            self.load_max = s.load_w if self.load_max is None else max(self.load_max, s.load_w)
        self._last_ts = s.ts


# ------------------------------------------------------------------- alerts
class AlertDetector:
    """Threshold alarms tuned to this bank.

    The per-battery limits matter here because the pack is mismatched: the
    inverter only ever reports the string total, so a pair running far above
    its safe voltage can hide inside a string reading that looks fine.
    """

    def __init__(self, store: Store, cells_series: int = 4,
                 per_batt_max_v: float = 15.2,
                 string_max_v: float = 58.4,
                 string_min_v: float = 47.0,
                 temp_max_c: float = 65.0):
        self.store = store
        self.cells = cells_series
        self.per_batt_max_v = per_batt_max_v
        self.string_max_v = string_max_v
        self.string_min_v = string_min_v
        self.temp_max_c = temp_max_c

    async def feed(self, s: Sample) -> None:
        if s.bat_v is not None:
            if s.bat_v > self.string_max_v:
                await self.store.raise_alert(
                    "critical", "string_overvoltage",
                    f"Bank at {s.bat_v:.2f} V -- above the {self.string_max_v:.1f} V "
                    f"ceiling. If the pack is mismatched the healthy batteries are "
                    f"taking far more than their share; check each one.",
                    value=s.bat_v, threshold=self.string_max_v, dedupe_minutes=15)

            # An evenly shared string would put this on each battery. With a
            # mismatched pack the real figure on the good ones is higher.
            implied = s.bat_v / self.cells
            if implied > self.per_batt_max_v:
                await self.store.raise_alert(
                    "warn", "per_battery_high",
                    f"String average is {implied:.2f} V per battery. On a "
                    f"mismatched pack the healthy ones sit well above this.",
                    value=implied, threshold=self.per_batt_max_v, dedupe_minutes=30)

            if s.bat_v < self.string_min_v and (s.bat_w or 0) > 0:
                await self.store.raise_alert(
                    "critical", "string_undervoltage",
                    f"Bank down to {s.bat_v:.2f} V while discharging -- the weakest "
                    f"batteries are near cell reversal.",
                    value=s.bat_v, threshold=self.string_min_v, dedupe_minutes=15)

        if s.inv_temp is not None and s.inv_temp > self.temp_max_c:
            await self.store.raise_alert(
                "warn", "inverter_hot", f"Inverter at {s.inv_temp:.0f} C",
                value=s.inv_temp, threshold=self.temp_max_c, dedupe_minutes=30)
