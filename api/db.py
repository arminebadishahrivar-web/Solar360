"""Database access for the API. Returns DataFrames, which is what analytics eats."""

from __future__ import annotations

import datetime as dt
import os

import asyncpg
import pandas as pd

DSN = os.environ.get("SOLAR360_DSN",
                     "postgresql://solar360:solar360@db:5432/solar360")

# The plant's timezone. Everything above this layer works in local time:
# "the 04:00-06:00 dawn window" and "which day a sample belongs to" are
# local-time questions, and answering them in UTC puts the dawn window in
# mid-morning and splits each day at 03:30.
TZ = os.environ.get("SOLAR360_TZ", "UTC")

_pool: asyncpg.Pool | None = None


async def pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DSN, min_size=1, max_size=8,
                                          command_timeout=60)
    return _pool


async def close() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def frame(sql: str, *args, index: str | None = "ts") -> pd.DataFrame:
    p = await pool()
    async with p.acquire() as con:
        rows = await con.fetch(sql, *args)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    if index and index in df.columns:
        df[index] = pd.to_datetime(df[index])
        df = df.set_index(index).sort_index()
        # Convert to plant-local time and KEEP the offset. Stripping it was
        # wrong twice: analytics then treated UTC wall-clock as local, and
        # the API emitted timestamps with no offset, which a browser reads
        # as its own local time -- so every chart sat 3.5 hours off while
        # the live reading beside it was correct.
        if df.index.tz is not None:
            df.index = df.index.tz_convert(TZ)
        else:
            df.index = df.index.tz_localize("UTC").tz_convert(TZ)
    return df


async def rows(sql: str, *args) -> list[dict]:
    p = await pool()
    async with p.acquire() as con:
        return [dict(r) for r in await con.fetch(sql, *args)]


async def one(sql: str, *args) -> dict | None:
    p = await pool()
    async with p.acquire() as con:
        r = await con.fetchrow(sql, *args)
    return dict(r) if r else None


def pick_resolution(start: dt.datetime, end: dt.datetime) -> str:
    """Choose raw / 1-minute / 5-minute by how much wall-clock is asked for.

    Keeps a one-year chart as cheap as a one-hour chart. Without this a
    year of 1 Hz data is 31 million rows at the browser.
    """
    span_h = (end - start).total_seconds() / 3600.0
    if span_h <= 6:
        return "sample"
    if span_h <= 72:
        return "sample_1m"
    return "sample_5m"


async def series(start: dt.datetime, end: dt.datetime,
                 columns: list[str] | None = None,
                 source: str | None = None) -> pd.DataFrame:
    table = pick_resolution(start, end)
    ts_col = "ts" if table == "sample" else "bucket"
    cols = columns or ["pv_w", "load_w", "grid_w", "bat_w", "bat_v", "soc", "bus_v"]
    available = ", ".join(cols)
    where = f"{ts_col} >= $1 AND {ts_col} < $2"
    args: list = [start, end]
    if source:
        where += " AND source = $3"
        args.append(source)
    sql = (f"SELECT {ts_col} AS ts, source, {available} FROM {table} "
           f"WHERE {where} ORDER BY {ts_col}")
    return await frame(sql, *args)


async def best_source() -> str | None:
    """Whichever source is producing the finest data right now.

    Modbus beats grott beats cloud. Lets the UI show the best available
    without the user choosing.
    """
    r = await one("""
        SELECT source FROM sample
        WHERE ts > now() - interval '15 minutes'
        GROUP BY source
        ORDER BY CASE source WHEN 'modbus' THEN 0 WHEN 'grott' THEN 1 ELSE 2 END
        LIMIT 1""")
    return r["source"] if r else None
