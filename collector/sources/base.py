"""Common sample shape and source interface.

Every source yields the same Sample, so nothing downstream -- storage,
analytics, the API, the frontend -- knows or cares which one is live.
Swapping the cloud source for Modbus is a config change, not a rewrite.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, asdict, fields
from typing import AsyncIterator, Optional


@dataclass
class Sample:
    ts: dt.datetime
    source: str

    pv_w: Optional[float] = None
    pv1_w: Optional[float] = None
    pv2_w: Optional[float] = None
    pv1_v: Optional[float] = None
    pv2_v: Optional[float] = None

    load_w: Optional[float] = None
    load_va: Optional[float] = None
    load_pct: Optional[float] = None

    grid_w: Optional[float] = None
    grid_v: Optional[float] = None
    ac_chg_w: Optional[float] = None

    bat_v: Optional[float] = None
    bat_w: Optional[float] = None
    bat_chg_a: Optional[float] = None
    bat_dis_a: Optional[float] = None
    soc: Optional[float] = None
    bus_v: Optional[float] = None

    inv_temp: Optional[float] = None
    dcdc_temp: Optional[float] = None
    status: Optional[int] = None

    def derive(self) -> "Sample":
        """Fill in what can be computed from what the source gave us.

        The cloud API has no grid channel at all, so grid power is
        reconstructed from the energy balance:

            grid = load - pv - battery_discharge

        That carries inverter conversion losses as error (about 10% in
        practice, and it can read slightly negative around midday). Modbus
        reports grid power directly in register 36, so when grid_w arrives
        measured it is left alone.
        """
        if self.pv_w is None and (self.pv1_w is not None or self.pv2_w is not None):
            self.pv_w = (self.pv1_w or 0.0) + (self.pv2_w or 0.0)

        # Battery power from the current pair, if power was not given directly.
        if self.bat_w is None and (self.bat_dis_a is not None or self.bat_chg_a is not None):
            if self.bat_v:
                net_a = (self.bat_dis_a or 0.0) - (self.bat_chg_a or 0.0)
                self.bat_w = net_a * self.bat_v

        if self.grid_w is None and self.load_w is not None:
            self.grid_w = self.load_w - (self.pv_w or 0.0) - (self.bat_w or 0.0)

        return self

    def as_row(self) -> dict:
        return asdict(self)


COLUMNS: tuple[str, ...] = tuple(f.name for f in fields(Sample))


class Source:
    """A data source. Implementations yield Samples until cancelled."""

    name = "base"

    async def start(self) -> None:  # pragma: no cover - trivial
        return None

    async def stop(self) -> None:  # pragma: no cover - trivial
        return None

    def stream(self) -> AsyncIterator[Sample]:
        raise NotImplementedError

    async def read_settings(self) -> dict[str, float]:
        """Program values, where the source can see them. Cloud cannot."""
        return {}
