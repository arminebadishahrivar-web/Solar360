#!/usr/bin/env python3
"""Tests for the analysis. Run them before trusting a number on the dashboard.

    python3 -I tools/test_analytics.py

No database and no network: the analytics are pure functions, so each case
is a DataFrame in and an assertion out. Several of these encode mistakes that
were actually made while building this, which is why they are worth keeping.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from api import analytics as A  # noqa: E402

PASS, FAIL = 0, 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}" + (f"\n         {detail}" if detail else ""))


def frame(rows: list[dict], start="2026-12-11 00:00", freq="5min") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq=freq)
    return pd.DataFrame(rows, index=idx)


# --------------------------------------------------------------------------
def test_ocv_curve() -> None:
    print("\nResting-voltage curve")
    check("full bank rests at 50.9 V, not the 54 V seen while charging",
          abs(A.ocv_from_soc(1.0) - 50.92) < 0.01)
    check("round trip through soc_from_ocv is stable",
          all(abs(A.soc_from_ocv(A.ocv_from_soc(s)) - s) < 1e-6
              for s in (0.3, 0.5, 0.72, 0.86, 1.0)))
    check("monotonic: more charge is always more volts",
          all(A.ocv_from_soc(a) < A.ocv_from_soc(b)
              for a, b in zip([0.2, 0.4, 0.6, 0.8], [0.4, 0.6, 0.8, 1.0])))
    # The failure that produced "165% charged" on the live page.
    check("a charging voltage extrapolates above 100%, so callers must guard",
          A.soc_from_ocv(53.98) > 1.0,
          "soc_from_ocv must NOT silently clamp -- the caller has to detect "
          "that the battery is not at rest.")


def test_step_hours() -> None:
    print("\nSample-interval detection")
    df5 = frame([{"pv_w": 1.0}] * 12, freq="5min")
    check("5-minute data reads as 5 minutes",
          abs(float(A._step_hours(df5).median()) - 5 / 60) < 1e-9)
    df1 = frame([{"pv_w": 1.0}] * 60, freq="1s")
    check("1-second data reads as 1 second",
          abs(float(A._step_hours(df1).median()) - 1 / 3600) < 1e-9)

    # A collector outage must not be integrated as one enormous sample.
    idx = list(pd.date_range("2026-12-11 00:00", periods=5, freq="5min"))
    idx.append(idx[-1] + dt.timedelta(hours=6))
    gapped = pd.DataFrame({"pv_w": [100.0] * 6}, index=pd.DatetimeIndex(idx))
    check("a six-hour gap is capped, not integrated as one sample",
          float(A._step_hours(gapped).max()) <= 3 * (5 / 60) + 1e-9,
          f"max step was {float(A._step_hours(gapped).max()):.3f} h")


def test_energy_integration() -> None:
    print("\nEnergy integration")
    # 1000 W held for one hour, sampled every 5 minutes, is 1 kWh.
    df = frame([{"pv_w": 1000.0, "load_w": 0.0, "bat_w": 0.0, "grid_w": 0.0}] * 12)
    r = A.daily_rollup(df)
    check("1000 W for 1 h integrates to 1.0 kWh",
          abs(r["pv_kwh"] - 1.0) < 0.02, f"got {r['pv_kwh']}")


def test_battery_share() -> None:
    print("\nBattery share by load band")
    rows = ([{"load_w": 2000.0, "bat_w": 1000.0, "pv_w": 500.0}] * 10
            + [{"load_w": 300.0, "bat_w": 0.0, "pv_w": 300.0}] * 10)
    share = {s["from_w"]: s for s in A.battery_share(frame(rows))}
    check("battery credited 50% of a 2000 W load it half-carried",
          abs(share[1500]["battery_pct"] - 50.0) < 0.1,
          f"got {share[1500]['battery_pct']}")
    check("solar credited 25% of that same load",
          abs(share[1500]["pv_pct"] - 25.0) < 0.1)
    check("grid gets the remainder, never negative",
          share[1500]["grid_pct"] >= 0)
    check("a band with no samples reports None rather than a false zero",
          share[500]["battery_pct"] is None and share[500]["samples"] == 0)


def test_curtailment() -> None:
    print("\nCurtailment")
    # Array can do 1000 W all day; load only ever asks for 400 W.
    capped = frame([{"pv_w": 400.0, "load_w": 400.0}] * 12)
    env = pd.Series({i: 1000.0 for i in range(96)})
    c = A.curtailment(capped, env)
    check("600 W of unused capability for 1 h is 0.6 kWh curtailed",
          abs(c["curtailed_kwh"] - 0.6) < 0.02, f"got {c['curtailed_kwh']}")
    check("nothing is recoverable when solar already covers the whole load",
          c["recoverable_kwh"] < 0.01, f"got {c['recoverable_kwh']}")

    # Now the load wants more than the array is giving, while capability spare.
    hungry = frame([{"pv_w": 400.0, "load_w": 900.0}] * 12)
    c2 = A.curtailment(hungry, env)
    check("500 W of unmet load against spare capability is recoverable",
          abs(c2["recoverable_kwh"] - 0.5) < 0.02, f"got {c2['recoverable_kwh']}")


def test_replay() -> None:
    print("\nSetpoint replay")
    # A steady 1500 W draw with no solar.
    load = frame([{"load_w": 1500.0, "pv_w": 0.0}] * 48)

    lo = A.replay_p12(load, p12_v=50.0, r_mohm=50, bank_ah=60, soc_start=1.0)
    hi = A.replay_p12(load, p12_v=49.0, r_mohm=50, bank_ah=60, soc_start=1.0)
    check("a lower threshold lets the battery deliver more",
          hi.battery_kwh > lo.battery_kwh,
          f"49 V gave {hi.battery_kwh} kWh vs 50 V {lo.battery_kwh} kWh")
    check("and therefore draws less from the grid",
          hi.grid_kwh < lo.grid_kwh)
    check("and discharges the bank further",
          hi.min_soc < lo.min_soc)

    # Hysteresis: without it the replay reports a handover every sample.
    check("handovers stay plausible, not one per sample",
          lo.transfers < len(load) / 4,
          f"{lo.transfers} handovers across {len(load)} samples")

    # Higher resistance means less current before the threshold is hit.
    stiff = A.replay_p12(load, p12_v=49.0, r_mohm=120, bank_ah=60, soc_start=1.0)
    check("a higher-resistance bank delivers less",
          stiff.battery_kwh <= hi.battery_kwh)

    check("the floor is respected",
          hi.min_soc >= 0.49, f"min soc {hi.min_soc}")

    runs = A.compare_p12(load, [50.0, 49.0], r_mohm=50, bank_ah=60)
    check("comparison expresses savings against the first run",
          runs[0]["grid_avoided_kwh"] == 0.0 and runs[1]["grid_avoided_kwh"] > 0)


def test_resistance() -> None:
    print("\nResistance estimate")
    check("no measurements gives None and an explanation, not a made-up number",
          A.resistance_estimate(pd.DataFrame())["r_mohm"] is None)
    meas = pd.DataFrame({"r_mohm": [45.0, 50.0, 55.0, 999.0],
                         "quality": [0.9, 0.9, 0.9, 0.05]})
    est = A.resistance_estimate(meas, min_quality=0.3)
    check("low-quality outliers are excluded",
          est["n"] == 3 and 45 <= est["r_mohm"] <= 55,
          f"got {est}")


def test_clear_sky() -> None:
    print("\nClear-sky ratio")
    summer = A.clear_sky_ratio(8.0, 172, 35.7, 2400)
    winter = A.clear_sky_ratio(8.0, 355, 35.7, 2400)
    check("the same yield scores better in winter than in summer",
          winter is not None and summer is not None and winter > summer,
          f"summer {summer}, winter {winter}")
    check("a zero-size array returns None rather than dividing by zero",
          A.clear_sky_ratio(5.0, 100, 35.7, 0) is None)


def test_empty_inputs() -> None:
    print("\nEmpty and degenerate input")
    empty = pd.DataFrame()
    check("rollup of nothing returns nothing", A.daily_rollup(empty) == {})
    check("share of nothing is an empty list", A.battery_share(empty) == [])
    check("curtailment of nothing is zero, not an error",
          A.curtailment(empty)["curtailed_kwh"] == 0.0)
    check("envelope of nothing is an empty series",
          A.capability_envelope(empty).empty)
    one = frame([{"pv_w": 100.0, "load_w": 100.0}])
    check("a single sample does not crash the rollup",
          isinstance(A.daily_rollup(one), dict))
    nan = frame([{"pv_w": np.nan, "load_w": np.nan, "bat_v": np.nan}] * 5)
    r = A.daily_rollup(nan)
    check("all-NaN input yields null fields, never NaN written to the database",
          r.get("bat_v_dawn") is None and r.get("pv_peak_w") is None,
          f"got {r.get('bat_v_dawn')!r} / {r.get('pv_peak_w')!r}")


def main() -> int:
    print("Solar360 analytics tests")
    for fn in (test_ocv_curve, test_step_hours, test_energy_integration,
               test_battery_share, test_curtailment, test_replay,
               test_resistance, test_clear_sky, test_empty_inputs):
        fn()
    print(f"\n{PASS} passed, {FAIL} failed\n")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
