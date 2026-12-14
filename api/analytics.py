"""The analysis Growatt's own portal does not do.

Everything here is pure: DataFrame in, numbers out, no database and no I/O,
so each function can be unit-tested against recorded data.

Three ideas carry most of the value:

  * An SPF inverter cannot export. Its PV output is capped by whatever the
    house happens to be drawing, so output is NOT a measure of what the array
    could make. Treating it as one makes a healthy array look like a failing
    one every winter. The capability envelope fixes that.

  * A battery's terminal voltage under load is OCV minus I*R. Nearly every
    confusing symptom on a lead-acid bank -- "it drops out at the first big
    load", "it shows 54 V but dies instantly" -- falls out of that one line.

  * Changing a setpoint is an experiment, and weather noise in winter is far
    larger than the effect being measured. Replaying a different setpoint
    against recorded data answers in minutes what a week of A/B testing
    cannot resolve.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

# A 48 V flooded lead-acid bank at rest. These are resting open-circuit
# voltages -- NOT charging setpoints. Confusing the two is the single most
# common error in inverter configuration: 54.0 V is a float CHARGING voltage,
# while a genuinely full bank reads about 50.9 V an hour after the charger
# stops.
OCV_FULL = 50.92      # 12.73 V per battery, 100%
OCV_20 = 47.20        # 11.80 V per battery, 20%
OCV_SLOPE = (OCV_FULL - OCV_20) / 0.80


def ocv_from_soc(soc_frac: float) -> float:
    """Resting terminal voltage for a state of charge. Linear is close
    enough over the 20-100% band that matters in service."""
    return OCV_20 + OCV_SLOPE * (soc_frac - 0.20)


def soc_from_ocv(v: float) -> float:
    return 0.20 + (v - OCV_20) / OCV_SLOPE


# ------------------------------------------------------- capability envelope
def capability_envelope(df: pd.DataFrame, bucket_min: int = 15,
                        quantile: float = 1.0) -> pd.Series:
    """The most the array has been seen to produce at each time of day.

    Indexed by minute-of-day bucket. Two errors pull in OPPOSITE directions,
    so this is an estimate and not a bound in either direction:

      * every observation was itself load-capped. If the house never drew
        much at 09:00 across the window, the 09:00 figure is low for that
        reason and not because the sun was weak. This understates capability.
      * the window contains both clear and cloudy days, and the maximum comes
        from the clearest. Applied to an overcast day, the difference is
        counted as curtailment when it was really weather. This overstates it.

    Use the trend across days, and judge a configuration change on the
    `recoverable` figure rather than on curtailment.
    """
    if df.empty or "pv_w" not in df:
        return pd.Series(dtype=float)
    d = df.dropna(subset=["pv_w"]).copy()
    if d.empty:
        return pd.Series(dtype=float)
    d["slot"] = (d.index.hour * 60 + d.index.minute) // bucket_min
    grp = d.groupby("slot")["pv_w"]
    return grp.max() if quantile >= 1.0 else grp.quantile(quantile)


def seasonal_envelope(df: pd.DataFrame, day, window_days: int = 14,
                      bucket_min: int = 15, quantile: float = 1.0) -> pd.Series:
    """Capability envelope built only from days near the one being analysed.

    A single envelope over the whole history is wrong, and wrong in a way
    that looks plausible: the sun is far higher in September than in
    December, so the all-time maximum at noon reflects a September day. Apply
    that to a December day and the seasonal difference is reported as
    curtailment -- which can exceed the day's entire production and makes a
    correctly behaving system look badly broken.

    A window of a few weeks either side tracks the season without needing a
    solar model, and degrades to the full history when there is not enough
    data around that date yet.
    """
    if df.empty:
        return pd.Series(dtype=float)
    centre = pd.Timestamp(day).normalize()
    # Match the index's awareness. The frame carries plant-local tz-aware
    # timestamps, and comparing those against a naive bound raises rather
    # than silently misbehaving -- which is the better failure, but it still
    # has to be handled here.
    if df.index.tz is not None:
        centre = (centre.tz_localize(df.index.tz) if centre.tz is None
                  else centre.tz_convert(df.index.tz))
    elif centre.tz is not None:
        centre = centre.tz_localize(None)
    lo = centre - pd.Timedelta(days=window_days)
    hi = centre + pd.Timedelta(days=window_days + 1)
    near = df[(df.index >= lo) & (df.index < hi)]
    # Fewer than a few days nearby is not an envelope, it is one day's curve.
    if near.empty or near.index.normalize().nunique() < 3:
        near = df
    return capability_envelope(near, bucket_min, quantile)


def curtailment(df: pd.DataFrame, envelope: pd.Series | None = None,
                bucket_min: int = 15, headroom_w: float = 50.0) -> dict:
    """How much solar the load shape threw away.

    Two different numbers, and the difference matters:

      * `curtailed_kwh` -- capability minus actual. The array could have made
        this but nothing wanted it. Only recoverable with storage or a
        shiftable load.
      * `recoverable_kwh` -- the part of the load that was served from
        elsewhere while the array had spare capability at that very moment.
        This is what a mode change can actually recover, and it is usually far
        smaller than the headline curtailment figure.
    """
    if df.empty:
        return {"curtailed_kwh": 0.0, "recoverable_kwh": 0.0,
                "throttle_h": 0.0, "hours": 0.0}

    d = df.copy()
    if envelope is None or envelope.empty:
        envelope = capability_envelope(d, bucket_min)
    if envelope.empty:
        return {"curtailed_kwh": 0.0, "recoverable_kwh": 0.0,
                "throttle_h": 0.0, "hours": 0.0}

    slot = (d.index.hour * 60 + d.index.minute) // bucket_min
    cap = pd.Series(slot, index=d.index).map(envelope).astype(float)

    dt_h = _step_hours(d)
    pv = d["pv_w"].fillna(0.0)
    load = d["load_w"].fillna(0.0) if "load_w" in d else pd.Series(0.0, index=d.index)

    spare = (cap - pv).clip(lower=0.0)
    throttled = spare > headroom_w

    # Of the load not met by PV, the part the array could have covered.
    deficit = (load - pv).clip(lower=0.0)
    recoverable = np.minimum(spare, deficit)

    return {
        "curtailed_kwh": float((spare * dt_h).sum() / 1000.0),
        "recoverable_kwh": float((recoverable * dt_h).sum() / 1000.0),
        "throttle_h": float((throttled * dt_h).sum()),
        "hours": float(dt_h.sum()),
    }


# ----------------------------------------------------------- battery sharing
def battery_share(df: pd.DataFrame,
                  buckets: tuple[float, ...] = (0, 500, 1000, 1500, 99999)) -> list[dict]:
    """What fraction of the load the battery actually carried, by load size.

    This is the metric to judge a P12 change on. Unlike a weekly energy total
    it conditions on load, so day-to-day weather cancels out and a single
    clear day is enough to tell whether a setting change did anything.
    """
    if df.empty or "load_w" not in df or "bat_w" not in df:
        return []
    d = df.dropna(subset=["load_w"]).copy()
    if d.empty:
        return []
    d["bat_out"] = d["bat_w"].clip(lower=0.0).fillna(0.0)
    d["pv_in"] = d["pv_w"].fillna(0.0) if "pv_w" in d else 0.0

    out = []
    for lo, hi in zip(buckets[:-1], buckets[1:]):
        sel = d[(d["load_w"] > lo) & (d["load_w"] <= hi)]
        if sel.empty:
            out.append({"from_w": lo, "to_w": None if hi > 90000 else hi,
                        "samples": 0, "battery_pct": None, "pv_pct": None,
                        "grid_pct": None, "mean_load_w": None})
            continue
        total = float(sel["load_w"].sum())
        bat = float(sel["bat_out"].sum())
        pv = float(np.minimum(sel["pv_in"], sel["load_w"]).sum())
        out.append({
            "from_w": lo,
            "to_w": None if hi > 90000 else hi,
            "samples": int(len(sel)),
            "mean_load_w": round(float(sel["load_w"].mean()), 1),
            "battery_pct": round(100.0 * bat / total, 1) if total else None,
            "pv_pct": round(100.0 * pv / total, 1) if total else None,
            "grid_pct": round(max(0.0, 100.0 * (total - bat - pv) / total), 1) if total else None,
        })
    return out


# ------------------------------------------------------------- resistance
def resistance_estimate(measurements: pd.DataFrame,
                        min_quality: float = 0.3) -> dict:
    """Weighted bank resistance from recorded load-step events."""
    if measurements is None or measurements.empty:
        return {"r_mohm": None, "n": 0, "spread": None,
                "note": "No load-step measurements yet. These need sub-minute "
                        "sampling; the cloud source cannot produce them."}
    d = measurements[measurements["quality"] >= min_quality]
    if d.empty:
        return {"r_mohm": None, "n": 0, "spread": None,
                "note": "Measurements exist but none were clean enough."}
    w = d["quality"].to_numpy()
    r = d["r_mohm"].to_numpy()
    mean = float(np.average(r, weights=w))
    return {
        "r_mohm": round(mean, 1),
        "n": int(len(d)),
        "spread": round(float(np.percentile(r, 84) - np.percentile(r, 16)), 1),
        "p16": round(float(np.percentile(r, 16)), 1),
        "p84": round(float(np.percentile(r, 84)), 1),
        "note": None,
    }


# ------------------------------------------------------- setpoint simulator
@dataclass
class ReplayResult:
    p12_v: float
    r_mohm: float
    battery_kwh: float          # energy the battery would have delivered
    grid_kwh: float             # grid energy still needed
    grid_avoided_kwh: float     # versus the baseline run
    transfers: int              # grid/battery handovers
    min_soc: float
    peak_carried_w: float       # largest load the battery held alone
    hours_on_battery: float


def replay_p12(df: pd.DataFrame, p12_v: float, r_mohm: float,
               bank_ah: float = 60.0, soc_start: float = 1.0,
               soc_floor: float = 0.50, charge_eff: float = 0.85,
               p13_v: float | None = None,
               recover_soc: float = 0.90,
               ac_charge_a: float = 1.0) -> ReplayResult:
    """Replay recorded load and PV against a different back-to-grid setpoint.

    The inverter hands the load to the grid when the battery's terminal
    voltage sags to P12. Terminal voltage is OCV(soc) - I*R, so the load the
    battery can hold is

        I_max = (OCV - P12) / R

    which is why a one-volt change in P12 roughly doubles the peak the bank
    can carry: it is the headroom, not the absolute voltage, that sets the
    current.

    Limits worth knowing before trusting the output: R is treated as constant
    (real resistance rises as a battery empties and as it ages), the OCV curve
    is a straight-line fit, and the simulation inherits the sample rate of the
    input -- five-minute averages hide the short peaks that actually trigger
    transfers, so a replay on cloud data understates them.
    """
    if df.empty:
        return ReplayResult(p12_v, r_mohm, 0, 0, 0, 0, soc_start, 0, 0)

    r_ohm = max(r_mohm, 1.0) / 1000.0
    cap_ah = bank_ah
    soc = float(np.clip(soc_start, 0.0, 1.0))
    dt_h = _step_hours(df).to_numpy()

    load = df["load_w"].fillna(0.0).to_numpy()
    pv = df["pv_w"].fillna(0.0).to_numpy() if "pv_w" in df else np.zeros_like(load)

    bat_kwh = grid_kwh = 0.0
    transfers = 0
    on_battery = False
    min_soc = soc
    peak_carried = 0.0
    hours_on_bat = 0.0

    for i in range(len(load)):
        step_h = float(dt_h[i])
        deficit = load[i] - pv[i]

        if deficit <= 0:
            # Surplus: charge, limited by what the bank can absorb.
            surplus_w = -deficit
            ah = surplus_w * step_h * charge_eff / max(ocv_from_soc(soc), 1.0)
            soc = min(1.0, soc + ah / cap_ah)
            if on_battery:
                hours_on_bat += step_h
            continue

        ocv = ocv_from_soc(soc)
        # Current the deficit demands, at roughly the terminal voltage.
        i_req = deficit / max(ocv, 1.0)
        terminal = ocv - i_req * r_ohm

        # Hysteresis, as the inverter actually behaves: it drops to grid when
        # the terminal sags to P12 and does not come back the instant the load
        # eases. Without it the replay reports dozens of handovers a day
        # instead of the handful that really happen.
        #
        # Recovery is modelled on state of charge, not on P13, and that is
        # deliberate. P13 is compared against the terminal voltage while the
        # AC charger is working, and polarization lifts a nearly-full bank
        # past 52 V on a trickle of current -- a genuinely full bank only
        # RESTS at about 50.9 V, so P13 can never be reached as an open-circuit
        # voltage. Testing P13 against OCV makes the battery look permanently
        # locked out. That gap between charged-looking and actually-charged is
        # the mechanism behind overnight flip-flop at higher charge currents.
        if on_battery:
            can_hold = terminal >= p12_v and soc > soc_floor
        else:
            can_hold = (soc >= recover_soc and terminal >= p12_v
                        and soc > soc_floor)

        if can_hold:
            if not on_battery:
                transfers += 1
                on_battery = True
            bat_kwh += deficit * step_h / 1000.0
            soc = max(0.0, soc - i_req * step_h / cap_ah)
            min_soc = min(min_soc, soc)
            peak_carried = max(peak_carried, float(load[i]))
            hours_on_bat += step_h
        else:
            if on_battery:
                transfers += 1
                on_battery = False
            # In line mode on an SBU inverter the grid carries the whole
            # load and solar is demoted to charging the battery -- it does
            # not serve the house. So grid takes the full load here, while
            # in battery mode above it takes nothing.
            grid_kwh += load[i] * step_h / 1000.0

            # The bank recharges from BOTH the AC charger at the P11 limit
            # and whatever the array is making. Leaving solar out of this
            # was wrong and made the comparison nonsense: the recovery from
            # a deep discharge took so long that the system sat in line mode
            # through the middle of the day, and a lower threshold came out
            # using MORE grid than a higher one -- non-monotonically, which
            # is the giveaway that it was an accounting artefact rather than
            # a real effect.
            solar_a = pv[i] / max(ocv, 1.0)
            soc = min(1.0, soc + (ac_charge_a + solar_a)
                      * charge_eff * step_h / cap_ah)

    return ReplayResult(
        p12_v=p12_v, r_mohm=r_mohm,
        battery_kwh=round(bat_kwh, 3), grid_kwh=round(grid_kwh, 3),
        grid_avoided_kwh=0.0, transfers=transfers,
        min_soc=round(min_soc, 3), peak_carried_w=round(peak_carried, 0),
        hours_on_battery=round(hours_on_bat, 2))


def compare_p12(df: pd.DataFrame, values: list[float], r_mohm: float,
                **kw) -> list[dict]:
    """Replay several setpoints and express each against the first."""
    runs = [replay_p12(df, v, r_mohm, **kw) for v in values]
    if not runs:
        return []
    base = runs[0].grid_kwh
    out = []
    for r in runs:
        d = asdict(r)
        d["grid_avoided_kwh"] = round(base - r.grid_kwh, 3)
        out.append(d)
    return out


# ------------------------------------------------------------ clear-sky trend
def clear_sky_ratio(day_kwh: float, day_of_year: int, latitude_deg: float,
                    array_wp: float) -> float | None:
    """Measured output over a geometric clear-sky expectation.

    Used for the soiling and degradation trend. A ratio that falls month over
    month while the shape of the daily curve stays the same points at the
    array; one that changes shape points at new shading.

    Deliberately crude -- it models geometry only, not weather. Trend over
    many days is the signal; a single day's value means nothing.
    """
    if array_wp <= 0:
        return None
    decl = 23.45 * math.sin(math.radians(360.0 * (284 + day_of_year) / 365.0))
    noon_elev = 90.0 - abs(latitude_deg - decl)
    if noon_elev <= 0:
        return None
    try:
        ha = math.degrees(math.acos(
            max(-1.0, min(1.0, -math.tan(math.radians(latitude_deg))
                          * math.tan(math.radians(decl))))))
    except ValueError:
        return None
    daylight_h = 2.0 * ha / 15.0
    expected_kwh = array_wp / 1000.0 * daylight_h * math.sin(math.radians(noon_elev)) * 0.62
    if expected_kwh <= 0:
        return None
    return round(day_kwh / expected_kwh, 3)


# ------------------------------------------------------------------- rollup
def daily_rollup(df: pd.DataFrame, envelope: pd.Series | None = None,
                 latitude: float = 35.7, array_wp: float = 2400.0) -> dict:
    """Everything the daily table needs, for one day of samples."""
    if df.empty:
        return {}
    dt_h = _step_hours(df)

    def energy(col: str, clip_low=None, clip_high=None) -> float:
        if col not in df:
            return 0.0
        s = df[col].fillna(0.0)
        if clip_low is not None:
            s = s.clip(lower=clip_low)
        if clip_high is not None:
            s = s.clip(upper=clip_high)
        return float((s * dt_h).sum() / 1000.0)

    cur = curtailment(df, envelope)
    shares = {b["from_w"]: b for b in battery_share(df)}
    pv_kwh = energy("pv_w")

    # Rested voltage before sunrise is the only honest state-of-charge
    # reading: under charge or load the terminal voltage says nothing.
    dawn = df.between_time("04:00", "06:00")
    dawn_v = None
    if not dawn.empty and "bat_v" in dawn and dawn["bat_v"].notna().any():
        dawn_v = float(dawn["bat_v"].median())
        if math.isnan(dawn_v):
            dawn_v = None

    mode_transitions = None
    if "bus_v" in df and df["bus_v"].notna().any():
        line = (df["bus_v"] > 445).astype(int)
        mode_transitions = int((line.diff().abs() > 0).sum())

    day = df.index[0].date()
    return {
        "day": day,
        "pv_kwh": round(pv_kwh, 3),
        "load_kwh": round(energy("load_w"), 3),
        "grid_kwh": round(energy("grid_w", clip_low=0.0), 3),
        "bat_dis_kwh": round(energy("bat_w", clip_low=0.0), 3),
        "bat_chg_kwh": round(-energy("bat_w", clip_high=0.0), 3),
        "curtailed_kwh": round(cur["curtailed_kwh"], 3),
        "recoverable_kwh": round(cur["recoverable_kwh"], 3),
        "throttle_h": round(cur["throttle_h"], 2),
        "pv_peak_w": _safe_max(df, "pv_w"),
        "load_peak_w": _safe_max(df, "load_w"),
        "grid_peak_w": _safe_max(df, "grid_w"),
        "bat_share_1000": (shares.get(1000) or {}).get("battery_pct"),
        "bat_share_1500": (shares.get(1500) or {}).get("battery_pct"),
        "mode_transitions": mode_transitions,
        "bat_v_dawn": round(dawn_v, 2) if dawn_v else None,
        "clear_sky_ratio": clear_sky_ratio(
            pv_kwh, day.timetuple().tm_yday, latitude, array_wp),
    }


# ------------------------------------------------------------------ helpers
def _step_hours(df: pd.DataFrame) -> pd.Series:
    """Hours each sample represents, from the gaps between timestamps.

    Derived rather than assumed, because the same analysis has to work on
    1-second Modbus data and 5-minute cloud data without being told which.
    """
    if len(df) < 2:
        return pd.Series([5.0 / 60.0] * len(df), index=df.index)
    deltas = pd.Series(df.index, index=df.index).diff().dt.total_seconds()
    median = float(deltas.median() or 300.0)
    # A gap means the collector was down, not that one sample covers hours.
    deltas = deltas.fillna(median).clip(upper=median * 3)
    return deltas / 3600.0


def _safe_max(df: pd.DataFrame, col: str) -> float | None:
    if col not in df or df[col].isna().all():
        return None
    return round(float(df[col].max()), 1)
