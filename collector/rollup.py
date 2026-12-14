"""Nightly rebuild of the daily summary table.

Without this the `daily` table only ever contains what the backfill tool put
there, so the Trends page, the dawn-voltage series and the clear-sky trend
all freeze at the day you last ran the backfill by hand -- while the Live and
Capability pages carry on updating. A dashboard that is fresh in some places
and stale in others is worse than one that is obviously stale, because
nothing on screen says which is which.

Recomputes a trailing window rather than just yesterday, so a day that was
summarised while samples were still arriving gets corrected, and a gap left
by a collector restart heals itself.
"""

from __future__ import annotations

import asyncio
import logging

import os

import pandas as pd

from .store import Store

TZ = os.environ.get("SOLAR360_TZ", "UTC")

log = logging.getLogger("solar360.rollup")

COLUMNS = ("ts", "pv_w", "load_w", "grid_w", "bat_w", "bat_v", "soc", "bus_v")


async def rebuild(store: Store, days: int, latitude: float,
                  array_wp: float) -> int:
    """Recompute the daily table for the last `days` days."""
    from api import analytics as A

    rows = await store.fetch(
        f"SELECT {', '.join(COLUMNS)} FROM sample "
        f"WHERE ts >= now() - ($1 || ' days')::interval ORDER BY ts",
        str(days))
    if not rows:
        return 0

    df = pd.DataFrame([dict(r) for r in rows])
    df["ts"] = pd.to_datetime(df["ts"])
    df = df.set_index("ts").sort_index()
    # Local time, offset kept: the dawn window and the day boundary are
    # local-time concepts.
    df.index = (df.index.tz_convert(TZ) if df.index.tz is not None
                else df.index.tz_localize("UTC").tz_convert(TZ))

    # The envelope needs more days than the rollup window -- a quiet week on
    # its own would make curtailment collapse toward zero -- but it must NOT
    # span seasons, or September's noon sun becomes December's "capability"
    # and the seasonal difference is reported as curtailment. So pull a wide
    # window here and let seasonal_envelope slice it per day.
    env_rows = await store.fetch(
        "SELECT ts, pv_w, load_w FROM sample "
        "WHERE ts >= now() - interval '120 days' ORDER BY ts")
    env_df = pd.DataFrame([dict(r) for r in env_rows])
    if not env_df.empty:
        env_df["ts"] = pd.to_datetime(env_df["ts"])
        env_df = env_df.set_index("ts").sort_index()
        env_df.index = (env_df.index.tz_convert(TZ) if env_df.index.tz is not None
                        else env_df.index.tz_localize("UTC").tz_convert(TZ))
    env_source = env_df if not env_df.empty else df

    written = 0
    for day, chunk in df.groupby(df.index.date):
        envelope = A.seasonal_envelope(env_source, day)
        r = A.daily_rollup(chunk, envelope, latitude=latitude, array_wp=array_wp)
        if not r:
            continue
        cols = [k for k in r if k != "day"]
        await store.execute(
            f"""INSERT INTO daily (day, {', '.join(cols)})
                VALUES ($1, {', '.join(f'${i + 2}' for i in range(len(cols)))})
                ON CONFLICT (day) DO UPDATE SET
                {', '.join(f'{c} = EXCLUDED.{c}' for c in cols)}""",
            day, *[r[c] for c in cols])
        written += 1
    return written


async def run_forever(store: Store, latitude: float, array_wp: float,
                      every_s: int = 3600, window_days: int = 7) -> None:
    """Keep the daily table current.

    Hourly rather than once at midnight: an hourly pass over a seven-day
    window costs almost nothing, and it means a restart at any hour leaves
    no hole, where a single midnight job would skip the whole day if the
    container happened to be down at the wrong minute.
    """
    # Give the collector a moment to write its first samples.
    await asyncio.sleep(60)
    while True:
        try:
            n = await rebuild(store, window_days, latitude, array_wp)
            if n:
                log.info("rollup: rebuilt %d day(s)", n)
        except Exception as exc:
            log.warning("rollup failed (%s); will retry", exc)
        await asyncio.sleep(every_s)
