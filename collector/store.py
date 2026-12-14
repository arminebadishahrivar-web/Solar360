"""Batched writes into TimescaleDB, plus the live-event side effects.

Samples are buffered and flushed as a single COPY-style insert, because at
1 Hz a round trip per row would spend most of the second waiting on the
database. Detectors that need to see each sample as it arrives (outage
start/end, resistance steps, alerts) run before buffering.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Iterable, Sequence

import asyncpg

from .sources.base import COLUMNS, Sample

log = logging.getLogger("solar360.store")

_INSERT = f"""
INSERT INTO sample ({', '.join(COLUMNS)})
VALUES ({', '.join(f'${i + 1}' for i in range(len(COLUMNS)))})
ON CONFLICT (ts, source) DO UPDATE SET
  {', '.join(f'{c} = COALESCE(EXCLUDED.{c}, sample.{c})'
             for c in COLUMNS if c not in ('ts', 'source'))}
"""


class Store:
    def __init__(self, dsn: str, flush_n: int = 60, flush_s: float = 5.0):
        self.dsn = dsn
        self.flush_n = flush_n
        self.flush_s = flush_s
        self._pool: asyncpg.Pool | None = None
        self._buf: list[Sample] = []
        self._last_flush = 0.0
        self._lock = asyncio.Lock()

    async def connect(self, retries: int = 30) -> None:
        last: Exception | None = None
        for attempt in range(retries):
            try:
                self._pool = await asyncpg.create_pool(
                    self.dsn, min_size=1, max_size=6, command_timeout=30)
                log.info("store: connected")
                return
            except Exception as exc:          # database still starting
                last = exc
                await asyncio.sleep(min(1.5 * (attempt + 1), 10))
        raise RuntimeError(f"could not reach the database: {last}")

    async def close(self) -> None:
        await self.flush()
        if self._pool:
            await self._pool.close()
            self._pool = None

    # ----------------------------------------------------------------- write
    async def add(self, s: Sample) -> None:
        async with self._lock:
            self._buf.append(s)
            due = (len(self._buf) >= self.flush_n
                   or (asyncio.get_running_loop().time() - self._last_flush) > self.flush_s)
        if due:
            await self.flush()

    async def flush(self) -> None:
        async with self._lock:
            batch, self._buf = self._buf, []
            self._last_flush = asyncio.get_running_loop().time()
        if not batch or not self._pool:
            return
        rows = [tuple(getattr(s, c) for c in COLUMNS) for s in batch]
        try:
            async with self._pool.acquire() as con:
                await con.executemany(_INSERT, rows)
        except Exception as exc:
            log.error("store: insert of %d rows failed: %s", len(batch), exc)

    async def write_many(self, samples: Sequence[Sample]) -> int:
        """Bulk path for the backfill tool."""
        if not samples or not self._pool:
            return 0
        rows = [tuple(getattr(s, c) for c in COLUMNS) for s in samples]
        async with self._pool.acquire() as con:
            await con.executemany(_INSERT, rows)
        return len(rows)

    # --------------------------------------------------------- derived rows
    async def record_settings(self, values: dict[str, float]) -> None:
        if not values or not self._pool:
            return
        now = dt.datetime.now(dt.timezone.utc)
        async with self._pool.acquire() as con:
            await con.executemany(
                """INSERT INTO setting_snapshot (ts, program, value)
                   VALUES ($1, $2, $3) ON CONFLICT DO NOTHING""",
                [(now, k, v) for k, v in values.items()])

    async def raise_alert(self, severity: str, code: str, message: str,
                          value: float | None = None,
                          threshold: float | None = None,
                          dedupe_minutes: int = 60) -> None:
        """Record an alert, suppressing repeats of the same code."""
        if not self._pool:
            return
        async with self._pool.acquire() as con:
            recent = await con.fetchval(
                """SELECT 1 FROM alert
                   WHERE code = $1 AND ts > now() - ($2 || ' minutes')::interval
                   LIMIT 1""", code, str(dedupe_minutes))
            if recent:
                return
            await con.execute(
                """INSERT INTO alert (severity, code, message, value, threshold)
                   VALUES ($1, $2, $3, $4, $5)""",
                severity, code, message, value, threshold)
        log.info("alert [%s] %s: %s", severity, code, message)

    async def save_resistance(self, ts: dt.datetime, delta_w: float,
                              delta_v: float, delta_a: float | None,
                              r_mohm: float, soc: float | None,
                              bat_v: float | None, quality: float) -> None:
        if not self._pool:
            return
        async with self._pool.acquire() as con:
            await con.execute(
                """INSERT INTO resistance_measurement
                   (ts, delta_w, delta_v, delta_a, r_mohm, soc, bat_v, quality)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING""",
                ts, delta_w, delta_v, delta_a, r_mohm, soc, bat_v, quality)

    async def open_outage(self, started: dt.datetime, soc: float | None) -> None:
        if not self._pool:
            return
        async with self._pool.acquire() as con:
            await con.execute(
                """INSERT INTO outage (started, soc_start)
                   VALUES ($1, $2) ON CONFLICT (started) DO NOTHING""",
                started, soc)

    async def close_outage(self, started: dt.datetime, ended: dt.datetime,
                           bat_wh: float, pv_wh: float, bat_v_min: float | None,
                           soc_end: float | None, load_max: float | None) -> None:
        if not self._pool:
            return
        async with self._pool.acquire() as con:
            await con.execute(
                """UPDATE outage SET ended = $2,
                       duration_s = EXTRACT(EPOCH FROM ($2 - started))::int,
                       bat_wh_out = $3, pv_wh = $4, bat_v_min = $5,
                       soc_end = $6, load_w_max = $7
                   WHERE started = $1""",
                started, ended, bat_wh, pv_wh, bat_v_min, soc_end, load_max)

    async def execute(self, sql: str, *args):
        async with self._pool.acquire() as con:
            return await con.execute(sql, *args)

    async def fetch(self, sql: str, *args) -> list[asyncpg.Record]:
        async with self._pool.acquire() as con:
            return await con.fetch(sql, *args)
