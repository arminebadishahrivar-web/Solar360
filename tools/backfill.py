#!/usr/bin/env python3
"""Load history into Solar360.

Two modes:

  --from-cloud   pull N days of 5-minute curves from the Growatt portal.
                 This is how you get the trend pages populated on day one
                 instead of waiting six months for them to fill.

  --from-csv     import CSVs you already have. Columns are matched by name
                 with a few aliases, so exports from other tools usually
                 import without editing.

Safe to re-run: rows are upserted on (ts, source).

    python3 tools/backfill.py --from-cloud --days 180
    python3 tools/backfill.py --from-csv data/battery_5min.csv
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from collector.sources.base import Sample  # noqa: E402
from collector.store import Store  # noqa: E402

# Accept the column names other Growatt tools emit.
ALIASES = {
    "vbat": "bat_v", "vBat": "bat_v", "battery_voltage": "bat_v",
    "pbat": "bat_w", "pBat": "bat_w", "battery_power": "bat_w",
    "pv": "pv_w", "ppv": "pv_w", "kw": "pv_w", "pv2": "pv_w",
    "load": "load_w", "outPutPower": "load_w",
    "vbus": "bus_v", "vBus": "bus_v",
    "capacity": "soc",
    "grid": "grid_w",
    "time": "ts", "datetime": "ts", "timestamp": "ts", "date": "ts",
}

NUMERIC = {f for f in Sample.__dataclass_fields__ if f not in ("ts", "source")}


def rows_from_csv(path: Path, source: str) -> list[Sample]:
    df = pd.read_csv(path)
    df = df.rename(columns={c: ALIASES.get(c, c) for c in df.columns})

    # Several aliases can land on the same target -- an export with both `kw`
    # and `pv2` gives two pv_w columns, and every later df["pv_w"] then
    # returns a DataFrame instead of a Series and blows up somewhere
    # unhelpful. Collapse duplicates here, preferring the column with the
    # most actual data rather than whichever came first.
    if df.columns.duplicated().any():
        keep: dict[str, pd.Series] = {}
        for name in df.columns.unique():
            block = df.loc[:, df.columns == name]
            if block.shape[1] == 1:
                keep[name] = block.iloc[:, 0]
            else:
                # Positional, not by label: the labels are the duplicates.
                best = int(block.notna().sum().to_numpy().argmax())
                keep[name] = block.iloc[:, best]
                print(f"  {path.name}: {block.shape[1]} columns mapped to "
                      f"'{name}'; kept the one with the most data")
        df = pd.DataFrame(keep)

    if "ts" not in df.columns:
        raise SystemExit(f"{path}: no timestamp column found "
                         f"(looked for ts/time/datetime/timestamp/date)")
    df["ts"] = pd.to_datetime(df["ts"], errors="coerce", utc=True)
    df = df.dropna(subset=["ts"])

    # A column that is almost entirely zero or empty carries no information,
    # but it is NOT harmless: the upsert treats 0.0 as a real reading, so
    # importing such a column overwrites good values already in the table
    # with zeros. Drop it instead.
    for col in [c for c in df.columns if c in NUMERIC]:
        s = pd.to_numeric(df[col], errors="coerce")
        if len(s) and (s.fillna(0) == 0).mean() > 0.95:
            df = df.drop(columns=[col])
            print(f"  {path.name}: '{col}' is >95% zero or empty -- dropped so "
                  f"it cannot overwrite real data")

    # Power columns are sometimes exported in kW. Detect it from the values
    # rather than trusting the header: a rooftop array and a house load never
    # peak below 50 W, so a peak under that means the units are kW.
    for col in ("pv_w", "load_w", "grid_w", "bat_w"):
        if col in df and df[col].notna().any():
            peak = float(pd.to_numeric(df[col], errors="coerce").abs().max())
            if 0 < peak < 50:
                df[col] = df[col] * 1000.0
                print(f"  {path.name}: '{col}' peaked at {peak:.3f} -- read as "
                      f"kW, scaled to W")

    out: list[Sample] = []
    for rec in df.to_dict("records"):
        s = Sample(ts=rec["ts"].to_pydatetime(), source=source)
        for field in NUMERIC:
            v = rec.get(field)
            if v is not None and pd.notna(v):
                setattr(s, field, float(v))
        if s.bat_v is not None and s.bat_v < 1:
            continue                      # inverter asleep: not a real reading
        # A row where every measured field is empty is padding from whatever
        # exported it, not an observation. Storing it would put phantom
        # zero-power samples into the rollups.
        if all(getattr(s, f) is None for f in
               ("bat_v", "pv_w", "load_w", "bat_w", "soc", "grid_w")):
            continue
        out.append(s.derive())
    return out


async def from_cloud(store: Store, days: int) -> int:
    from collector.config import Config
    from collector.sources.cloud import CloudSource

    cfg = Config()
    src = CloudSource(cfg.growatt_user, cfg.growatt_pass, cfg.plant_id,
                      cfg.storage_sn, tz=cfg.timezone)
    await src.start()
    total = 0
    today = dt.datetime.now(src.tz).date()
    try:
        for n in range(days, -1, -1):
            day = today - dt.timedelta(days=n)
            try:
                samples = await src.fetch_day(day)
            except Exception as exc:
                print(f"  {day}: {type(exc).__name__}: {exc}")
                continue
            if samples:
                total += await store.write_many(samples)
            print(f"  {day}: {len(samples):4d} samples   (running total {total})")
    finally:
        await src.stop()
    return total


async def refresh_daily(store: Store, latitude: float, array_wp: float) -> int:
    """Recompute the daily rollup table from whatever samples exist."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from api import analytics as A

    rows = await store.fetch(
        "SELECT ts, pv_w, load_w, grid_w, bat_w, bat_v, soc, bus_v "
        "FROM sample ORDER BY ts")
    if not rows:
        return 0
    df = pd.DataFrame([dict(r) for r in rows])
    df["ts"] = pd.to_datetime(df["ts"])
    df = df.set_index("ts").sort_index()
    tz = os.environ.get("SOLAR360_TZ", "UTC")
    df.index = (df.index.tz_convert(tz) if df.index.tz is not None
                else df.index.tz_localize("UTC").tz_convert(tz))

    n = 0
    for day, chunk in df.groupby(df.index.date):
        # Per-day envelope: one envelope over the whole history would read
        # the seasonal drop from September to December as curtailment.
        env = A.seasonal_envelope(df, day)
        r = A.daily_rollup(chunk, env, latitude=latitude, array_wp=array_wp)
        if not r:
            continue
        cols = [k for k in r if k != "day"]
        await store.execute(
            f"""INSERT INTO daily (day, {', '.join(cols)})
                VALUES ($1, {', '.join(f'${i + 2}' for i in range(len(cols)))})
                ON CONFLICT (day) DO UPDATE SET
                {', '.join(f'{c} = EXCLUDED.{c}' for c in cols)}""",
            day, *[r[c] for c in cols])
        n += 1
    return n


async def amain() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-cloud", action="store_true")
    ap.add_argument("--from-csv", nargs="+", type=Path, default=[])
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--source", default=None,
                    help="tag imported rows with this source name")
    ap.add_argument("--dsn", default=os.environ.get(
        "SOLAR360_DSN", "postgresql://solar360:solar360@localhost:5432/solar360"))
    ap.add_argument("--latitude", type=float,
                    default=float(os.environ.get("SOLAR360_LAT", "35.7")))
    ap.add_argument("--array-wp", type=float,
                    default=float(os.environ.get("SOLAR360_ARRAY_WP", "2400")))
    ap.add_argument("--no-rollup", action="store_true")
    args = ap.parse_args()

    if not args.from_cloud and not args.from_csv:
        ap.error("give --from-cloud or --from-csv")

    store = Store(args.dsn)
    await store.connect()
    total = 0
    try:
        if args.from_cloud:
            print(f"Fetching {args.days} days from the Growatt portal...")
            total += await from_cloud(store, args.days)

        for path in args.from_csv:
            if not path.exists():
                print(f"  {path}: not found, skipping")
                continue
            samples = rows_from_csv(path, args.source or "cloud")
            total += await store.write_many(samples)
            print(f"  {path.name}: {len(samples)} samples")

        await store.flush()
        print(f"\n{total} samples written.")

        if not args.no_rollup:
            n = await refresh_daily(store, args.latitude, args.array_wp)
            print(f"{n} daily rows rebuilt.")
    finally:
        await store.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(amain()))
