"""Solar360 API.

Each endpoint backs one view. Analytics live in analytics.py and are pure, so
the same functions serve the API, the nightly rollup and the tests.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from . import analytics as A
from . import db

app = FastAPI(title="Solar360 API", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in
                   os.environ.get("SOLAR360_CORS", "*").split(",")],
    allow_methods=["*"], allow_headers=["*"])

LAT = float(os.environ.get("SOLAR360_LAT", "35.7"))
ARRAY_WP = float(os.environ.get("SOLAR360_ARRAY_WP", "2400"))
BANK_AH = float(os.environ.get("SOLAR360_BANK_AH", "60"))
CELLS = int(os.environ.get("SOLAR360_CELLS_SERIES", "4"))


@app.on_event("shutdown")
async def _shutdown() -> None:
    await db.close()


def _window(hours: float | None, days: float | None) -> tuple[dt.datetime, dt.datetime]:
    # Timezone-aware: the ts column is timestamptz, and utcnow() is both
    # deprecated and ambiguous at the driver boundary.
    end = dt.datetime.now(dt.timezone.utc)
    span = dt.timedelta(hours=hours) if hours else dt.timedelta(days=days or 1)
    return end - span, end


# ------------------------------------------------------------------- health
@app.get("/api/health")
async def health() -> dict:
    try:
        last = await db.one("SELECT max(ts) AS ts, count(*) AS n FROM sample")
        src = await db.best_source()
        age_s = None
        if last and last["ts"]:
            age_s = (dt.datetime.now(dt.timezone.utc) - last["ts"]).total_seconds()
        return {"ok": True, "samples": (last or {}).get("n", 0),
                "last_sample": (last or {}).get("ts"),
                "age_s": round(age_s) if age_s is not None else None,
                "active_source": src,
                "stale": age_s is not None and age_s > 900}
    except Exception as exc:
        raise HTTPException(503, f"database unreachable: {exc}")


# --------------------------------------------------------------------- live
def enrich(row: dict) -> dict:
    """Add the derived figures the Live page needs.

    Shared by /api/live and /api/stream deliberately. When only the REST
    endpoint enriched, every SSE message overwrote the enriched payload with
    a bare database row, so the per-battery voltage went blank and the power
    flow diagram lost all its arrows a few seconds after the page loaded.
    """
    out = dict(row)
    # How the flow splits. Built around the MEASURED grid figure rather
    # than re-deriving it, because in line mode this inverter hands the whole
    # load to the grid and demotes solar to charging the battery -- so solar
    # is often producing while contributing nothing to the house.
    pv = out.get("pv_w") or 0.0
    load = out.get("load_w") or 0.0
    bat = out.get("bat_w") or 0.0
    grid = out.get("grid_w")

    if grid is None:                       # no measured channel: fall back
        grid = max(0.0, load - pv - max(bat, 0.0))
    grid_to_load = min(max(grid, 0.0), load)
    batt_to_load = max(bat, 0.0)
    pv_to_load = max(0.0, load - grid_to_load - batt_to_load)
    pv_to_batt = max(0.0, min(pv - pv_to_load, max(-bat, 0.0)))

    out["pv_to_load_w"] = round(pv_to_load, 1)
    out["pv_to_batt_w"] = round(pv_to_batt, 1)
    out["batt_to_load_w"] = round(batt_to_load, 1)
    out["grid_to_load_w"] = round(grid_to_load, 1)
    if out.get("bat_v"):
        out["per_battery_v"] = round(out["bat_v"] / CELLS, 2)
        # State of charge can ONLY be read from a resting voltage. With any
        # real current flowing, the terminal shows charger polarization or IR
        # drop instead of stored energy -- feeding a 54 V charging voltage to
        # the resting curve returns "165% charged", which is how this reading
        # misleads people into thinking a flat bank is full.
        # Two tests, because neither alone is enough. The SPF reports 0 W
        # while float-charging at a current below its reporting resolution,
        # so "no current" does not mean "at rest" -- but a bank above about
        # 51 V is being charged by definition, whatever the power register
        # says, because a genuinely full one rests at 50.9 V.
        at_rest = (abs(out.get("bat_w") or 0.0) < 20.0
                   and out["bat_v"] <= A.OCV_FULL + 0.3)
        out["soc_reading_valid"] = at_rest
        if at_rest:
            frac = A.soc_from_ocv(out["bat_v"])
            out["rested_soc_estimate"] = round(100 * min(max(frac, 0.0), 1.0), 1)
            out["soc_note"] = None
        else:
            out["rested_soc_estimate"] = None
            out["soc_note"] = (
                "Battery is under load or charging, so its voltage does not "
                "indicate state of charge. The last reliable reading is the "
                "resting voltage before sunrise.")
    return out


@app.get("/api/live")
async def live() -> dict:
    src = await db.best_source()
    row = await db.one(
        "SELECT * FROM sample WHERE ($1::text IS NULL OR source = $1) "
        "ORDER BY ts DESC LIMIT 1", src)
    if not row:
        return {"empty": True,
                "hint": "No samples yet. Check the collector logs."}
    return enrich(row)


@app.get("/api/stream")
async def stream():
    """Server-sent events for the live page."""
    async def gen():
        last_ts = None
        while True:
            try:
                row = await db.one("SELECT * FROM sample ORDER BY ts DESC LIMIT 1")
                if row and row["ts"] != last_ts:
                    last_ts = row["ts"]
                    payload = {k: (v.isoformat() if isinstance(v, dt.datetime) else v)
                               for k, v in enrich(row).items()}
                    yield f"data: {json.dumps(payload)}\n\n"
                else:
                    yield ": keepalive\n\n"
            except Exception:
                yield ": error\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ series
@app.get("/api/series")
async def get_series(hours: float | None = None, days: float | None = None,
                     source: str | None = None) -> dict:
    start, end = _window(hours, days)
    df = await db.series(start, end, source=source)
    if df.empty:
        return {"points": [], "resolution": db.pick_resolution(start, end)}
    df = df.drop(columns=[c for c in ("source",) if c in df])
    df = df.round(2).where(pd.notna(df), None)
    return {
        "resolution": db.pick_resolution(start, end),
        "points": [{"ts": i.isoformat(), **r}
                   for i, r in zip(df.index, df.to_dict("records"))],
    }


# ------------------------------------------------- capability & curtailment
@app.get("/api/capability")
async def capability(days: int = 1, envelope_days: int = 60) -> dict:
    """Actual output against what the array has shown it can do.

    The envelope is built from a longer window than the day being shown,
    because it needs to have seen a high-load moment at each time of day to
    know what the array can reach then.
    """
    end = dt.datetime.now(dt.timezone.utc)
    env_df = await db.series(end - dt.timedelta(days=envelope_days), end,
                             columns=["pv_w", "load_w"])
    day_df = await db.series(end - dt.timedelta(days=days), end,
                             columns=["pv_w", "load_w", "grid_w", "bat_w"])
    if day_df.empty:
        return {"points": [], "summary": {}}

    # Centred on the window being shown, not the whole history: an all-time
    # envelope reports the seasonal fall in sun angle as curtailment.
    env = A.seasonal_envelope(env_df if not env_df.empty else day_df,
                              day_df.index[-1].date())
    summary = A.curtailment(day_df, env)

    slot = (day_df.index.hour * 60 + day_df.index.minute) // 15
    cap = pd.Series(slot, index=day_df.index).map(env)
    points = [{"ts": i.isoformat(),
               "pv_w": _n(day_df["pv_w"].get(i)),
               "load_w": _n(day_df["load_w"].get(i)),
               "capability_w": _n(cap.get(i))}
              for i in day_df.index]
    summary["note"] = (
        "Capability is the most the array has been seen to make at each time "
        "of day, taken from days near this one so the comparison stays within "
        "the same season. Two errors pull opposite ways: every observation "
        "was itself capped by household load, which understates capability; "
        "and the maximum comes from the clearest day in the window, which "
        "overstates it on an overcast one. Treat curtailment as an estimate "
        "and judge configuration changes on the recoverable figure.")
    return {"points": points, "summary": summary,
            "envelope_days": envelope_days}


# ----------------------------------------------------------------- battery
@app.get("/api/battery")
async def battery(days: int = 7) -> dict:
    end = dt.datetime.now(dt.timezone.utc)
    start = end - dt.timedelta(days=days)
    df = await db.series(start, end,
                         columns=["bat_v", "bat_w", "soc", "load_w", "pv_w"])
    meas = await db.frame(
        "SELECT ts, r_mohm, quality, soc, delta_a, delta_v FROM "
        "resistance_measurement WHERE ts >= $1 ORDER BY ts", start)

    acceptance = []
    if not df.empty and "bat_v" in df:
        d = df.dropna(subset=["bat_v", "bat_w"])
        if not d.empty:
            step = max(1, len(d) // 1500)          # keep the scatter drawable
            for i in d.index[::step]:
                acceptance.append({
                    "ts": i.isoformat(),
                    "bat_v": _n(d["bat_v"].get(i)),
                    "bat_w": _n(d["bat_w"].get(i)),
                    "soc": _n(d["soc"].get(i) if "soc" in d else None),
                })

    dawn = await db.rows("""
        SELECT day, bat_v_dawn FROM daily
        WHERE day >= $1::date AND bat_v_dawn IS NOT NULL
        ORDER BY day""", start.date())

    return {
        "acceptance": acceptance,
        "resistance": A.resistance_estimate(meas),
        "share": A.battery_share(df) if not df.empty else [],
        "dawn_ocv": dawn,
        "note": (
            "Resting voltage before sunrise is the only trustworthy state-of-"
            "charge reading. Under charge or load the terminal voltage reflects "
            "current and polarization, not stored energy. A full 48 V bank "
            "rests near 50.9 V -- the 54 V you see while charging is a "
            "charging setpoint, not a full battery."),
    }


# ------------------------------------------------------------------- grid
@app.get("/api/grid")
async def grid(days: int = 30) -> dict:
    end = dt.datetime.now(dt.timezone.utc)
    start = end - dt.timedelta(days=days)
    outages = await db.rows("""
        SELECT id, started, ended, duration_s, bat_wh_out, pv_wh,
               bat_v_min, soc_start, soc_end, load_w_max
        FROM outage WHERE started >= $1 ORDER BY started DESC""", start)

    heat = await db.rows("""
        SELECT EXTRACT(HOUR FROM bucket)::int AS hour,
               AVG(GREATEST(grid_w, 0))        AS grid_w
        FROM sample_5m WHERE bucket >= $1
        GROUP BY 1 ORDER BY 1""", start)

    has_grid_v = await db.one(
        "SELECT 1 AS yes FROM sample WHERE grid_v IS NOT NULL "
        "AND ts >= $1 LIMIT 1", start)

    return {
        "outages": outages,
        "by_hour": [{"hour": r["hour"], "grid_w": round(float(r["grid_w"] or 0), 1)}
                    for r in heat],
        "outage_detection": bool(has_grid_v),
        "note": None if has_grid_v else (
            "Outage detection is off: it needs a real grid-voltage reading, "
            "which only the Modbus source provides. The cloud API publishes no "
            "grid-voltage channel, and the bus-voltage proxy is unreliable in "
            "daylight because PV lifts the bus."),
    }


# ------------------------------------------------------------------- peaks
@app.get("/api/peaks")
async def peaks(days: int = 7, top: int = 20) -> dict:
    end = dt.datetime.now(dt.timezone.utc)
    start = end - dt.timedelta(days=days)
    df = await db.series(start, end,
                         columns=["load_w", "pv_w", "bat_w", "grid_w", "bat_v"])
    if df.empty:
        return {"share": [], "duration_curve": [], "events": []}

    load = df["load_w"].dropna().sort_values(ascending=False)
    n = len(load)
    curve = [{"pct": round(100.0 * i / n, 2), "w": round(float(v), 1)}
             for i, v in list(enumerate(load))[::max(1, n // 200)]]

    ev = df.nlargest(top, "load_w")
    events = [{"ts": i.isoformat(),
               "load_w": _n(ev["load_w"].get(i)),
               "pv_w": _n(ev["pv_w"].get(i)),
               "bat_w": _n(ev["bat_w"].get(i)),
               "grid_w": _n(ev["grid_w"].get(i)),
               "bat_v": _n(ev["bat_v"].get(i))} for i in ev.index]

    return {"share": A.battery_share(df), "duration_curve": curve,
            "events": events}


@app.get("/api/replay")
async def replay(days: int = 1,
                 p12: list[float] = Query(default=[50.0, 49.0, 48.0]),
                 r_mohm: float | None = None,
                 ac_charge_a: float = 1.0,
                 soc_start: float = 1.0) -> dict:
    """Replay recorded load and PV against different P12 setpoints.

    Answers in seconds what a week of A/B testing cannot: in winter the
    day-to-day variation in solar yield is far larger than the effect of a
    setpoint change, so comparing one week to the next measures weather.
    """
    end = dt.datetime.now(dt.timezone.utc)
    df = await db.series(end - dt.timedelta(days=days), end,
                         columns=["load_w", "pv_w", "bat_v"])
    if df.empty:
        raise HTTPException(404, "no data in that window")

    if r_mohm is None:
        meas = await db.frame(
            "SELECT ts, r_mohm, quality FROM resistance_measurement "
            "WHERE ts >= $1", end - dt.timedelta(days=30))
        est = A.resistance_estimate(meas)
        r_mohm = est["r_mohm"] or 50.0
        measured = est["r_mohm"] is not None
    else:
        measured = False

    runs = A.compare_p12(df, list(p12), r_mohm=r_mohm, bank_ah=BANK_AH,
                         soc_start=soc_start, ac_charge_a=ac_charge_a)
    return {
        "r_mohm": r_mohm,
        "r_measured": measured,
        "runs": runs,
        "caveats": [
            "Bank resistance is treated as constant. In reality it rises as "
            "the battery empties and as it ages.",
            "The replay inherits the sample rate of the recorded data. On "
            "5-minute cloud data, short peaks are averaged away and the "
            "transfer count is understated.",
            "Recovery from grid back to battery is modelled on state of "
            "charge, not on P13: P13 is compared against the terminal voltage "
            "while charging, which polarization lifts well above the resting "
            "voltage of even a full bank.",
        ] + ([] if measured else [
            "No measured resistance available, so 50 mOhm was assumed. "
            "Connect the Modbus source to replace this with a measured value."
        ]),
    }


# ------------------------------------------------------------------ trends
@app.get("/api/trends")
async def trends(days: int = 180) -> dict:
    start = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).date()
    rows = await db.rows("SELECT * FROM daily WHERE day >= $1 ORDER BY day", start)
    monthly = await db.rows("""
        SELECT date_trunc('month', day)::date AS month,
               AVG(pv_kwh) AS pv_kwh, AVG(clear_sky_ratio) AS ratio,
               MAX(pv_peak_w) AS peak_w, COUNT(*) AS days
        FROM daily WHERE day >= $1 GROUP BY 1 ORDER BY 1""", start)
    return {"daily": rows, "monthly": monthly,
            "note": ("Clear-sky ratio models geometry only, not weather. The "
                     "trend across months is the signal; a single day means "
                     "nothing. A falling ratio with an unchanged daily curve "
                     "shape points at soiling or degradation; a change in "
                     "shape points at new shading.")}


# ---------------------------------------------------------- settings/alerts
@app.get("/api/settings")
async def settings() -> dict:
    rows = await db.rows("""
        SELECT DISTINCT ON (program) program, value, ts
        FROM setting_snapshot ORDER BY program, ts DESC""")
    history = await db.rows("""
        SELECT program, value, ts FROM setting_snapshot
        WHERE ts > now() - interval '90 days' ORDER BY ts DESC LIMIT 200""")
    return {"current": rows, "history": history,
            "note": None if rows else (
                "Program values are read from the inverter's holding registers, "
                "which needs the Modbus source. Until then this page is empty "
                "and the front panel is the only place the real values live.")}


@app.get("/api/alerts")
async def alerts(limit: int = 100, include_acked: bool = False) -> dict:
    sql = ("SELECT * FROM alert " +
           ("" if include_acked else "WHERE acked = false ") +
           "ORDER BY ts DESC LIMIT $1")
    return {"alerts": await db.rows(sql, limit)}


@app.post("/api/alerts/{alert_id}/ack")
async def ack(alert_id: int) -> dict:
    p = await db.pool()
    async with p.acquire() as con:
        await con.execute("UPDATE alert SET acked = true WHERE id = $1", alert_id)
    return {"ok": True}


def _n(v) -> float | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None
