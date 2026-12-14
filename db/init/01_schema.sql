-- Solar360 schema -- Growatt SPF 6000 ES Plus
--
-- Plain PostgreSQL. Runs on any Postgres 14+ with no extensions.
-- 02_timescale.sql upgrades this to hypertables and continuous aggregates
-- if TimescaleDB happens to be installed; nothing here depends on it.

-- ---------------------------------------------------------------- raw samples
CREATE TABLE IF NOT EXISTS sample (
    ts          TIMESTAMPTZ      NOT NULL,
    source      TEXT             NOT NULL,         -- cloud | modbus | grott

    pv_w        REAL,                              -- total PV power
    pv1_w       REAL,
    pv2_w       REAL,
    pv1_v       REAL,
    pv2_v       REAL,

    load_w      REAL,                              -- inverter output to the house
    load_va     REAL,
    load_pct    REAL,

    grid_w      REAL,                              -- positive = importing
    grid_v      REAL,                              -- modbus only
    ac_chg_w    REAL,                              -- grid power into the battery

    bat_v       REAL,
    bat_w       REAL,                              -- positive = discharging
    bat_chg_a   REAL,                              -- modbus only
    bat_dis_a   REAL,                              -- modbus only
    soc         REAL,
    bus_v       REAL,

    inv_temp    REAL,
    dcdc_temp   REAL,
    status      SMALLINT,

    PRIMARY KEY (ts, source)
);

CREATE INDEX IF NOT EXISTS sample_source_ts ON sample (source, ts DESC);
CREATE INDEX IF NOT EXISTS sample_ts ON sample (ts DESC);

-- ------------------------------------------------------------------ rollups
-- Plain views. On a TimescaleDB install these are replaced by continuous
-- aggregates with the same names and columns, so the API's SQL is identical
-- either way and nothing above this layer knows the difference.
CREATE OR REPLACE VIEW sample_1m AS
SELECT date_trunc('minute', ts)            AS bucket,
       source,
       AVG(pv_w)      AS pv_w,
       AVG(load_w)    AS load_w,
       MAX(load_w)    AS load_w_max,
       AVG(grid_w)    AS grid_w,
       MAX(grid_w)    AS grid_w_max,
       AVG(bat_w)     AS bat_w,
       AVG(bat_v)     AS bat_v,
       MIN(bat_v)     AS bat_v_min,
       MAX(bat_v)     AS bat_v_max,
       AVG(soc)       AS soc,
       AVG(bus_v)     AS bus_v,
       AVG(inv_temp)  AS inv_temp,
       MAX(status)    AS status,
       COUNT(*)       AS n
FROM sample GROUP BY 1, 2;

CREATE OR REPLACE VIEW sample_5m AS
SELECT to_timestamp(floor(EXTRACT(EPOCH FROM ts) / 300) * 300) AS bucket,
       source,
       AVG(pv_w)      AS pv_w,
       AVG(load_w)    AS load_w,
       MAX(load_w)    AS load_w_max,
       AVG(grid_w)    AS grid_w,
       MAX(grid_w)    AS grid_w_max,
       AVG(bat_w)     AS bat_w,
       AVG(bat_v)     AS bat_v,
       MIN(bat_v)     AS bat_v_min,
       MAX(bat_v)     AS bat_v_max,
       AVG(soc)       AS soc,
       AVG(bus_v)     AS bus_v,
       AVG(inv_temp)  AS inv_temp,
       MAX(status)    AS status,
       COUNT(*)       AS n
FROM sample GROUP BY 1, 2;

-- ------------------------------------------------------------- derived tables

-- One row per detected grid outage. Needs a real grid-voltage reading, so it
-- only fills when the Modbus source is running; the cloud API and grott do
-- not publish grid voltage on this inverter.
CREATE TABLE IF NOT EXISTS outage (
    id              BIGSERIAL PRIMARY KEY,
    started         TIMESTAMPTZ NOT NULL,
    ended           TIMESTAMPTZ,
    duration_s      INTEGER,
    bat_wh_out      REAL,
    pv_wh           REAL,
    bat_v_min       REAL,
    soc_start       REAL,
    soc_end         REAL,
    load_w_max      REAL,
    UNIQUE (started)
);

-- Internal resistance from load-step events. Needs sub-minute sampling to
-- mean anything: on 5-minute data the step is averaged away, and what looks
-- like resistance is usually surface-charge collapse.
CREATE TABLE IF NOT EXISTS resistance_measurement (
    ts          TIMESTAMPTZ NOT NULL PRIMARY KEY,
    delta_w     REAL NOT NULL,
    delta_v     REAL NOT NULL,
    delta_a     REAL,
    r_mohm      REAL NOT NULL,
    soc         REAL,
    bat_v       REAL,
    quality     REAL
);

CREATE TABLE IF NOT EXISTS alert (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    severity    TEXT NOT NULL,
    code        TEXT NOT NULL,
    message     TEXT NOT NULL,
    value       REAL,
    threshold   REAL,
    acked       BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS alert_ts ON alert (ts DESC);
CREATE INDEX IF NOT EXISTS alert_open ON alert (acked, ts DESC);

-- Inverter program values read back from the unit, so a change in behaviour
-- can be tied to a setting change instead of guessed at.
CREATE TABLE IF NOT EXISTS setting_snapshot (
    ts          TIMESTAMPTZ NOT NULL,
    program     TEXT NOT NULL,
    value       REAL NOT NULL,
    raw         INTEGER,
    PRIMARY KEY (ts, program)
);

CREATE TABLE IF NOT EXISTS daily (
    day              DATE PRIMARY KEY,
    pv_kwh           REAL,
    load_kwh         REAL,
    grid_kwh         REAL,
    bat_chg_kwh      REAL,
    bat_dis_kwh      REAL,
    curtailed_kwh    REAL,
    recoverable_kwh  REAL,
    throttle_h       REAL,
    pv_peak_w        REAL,
    load_peak_w      REAL,
    grid_peak_w      REAL,
    bat_share_1000   REAL,
    bat_share_1500   REAL,
    mode_transitions INTEGER,
    bat_v_dawn       REAL,
    clear_sky_ratio  REAL,
    outage_count     INTEGER,
    outage_s         INTEGER
);

-- Most the array has been seen to make at each minute of the day, per month.
CREATE TABLE IF NOT EXISTS envelope (
    month         SMALLINT NOT NULL,
    minute_of_day SMALLINT NOT NULL,
    max_w         REAL NOT NULL,
    observed_at   DATE,
    PRIMARY KEY (month, minute_of_day)
);

CREATE OR REPLACE VIEW latest AS
SELECT DISTINCT ON (source) *
FROM sample ORDER BY source, ts DESC;
