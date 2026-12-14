-- Optional upgrade. Runs only if TimescaleDB is available; otherwise it is a
-- no-op and the plain views from 01_schema.sql keep serving the same columns.
--
-- Worth having once the Modbus source runs at 1 Hz (86,400 rows a day).
-- At the 5-minute cloud rate the plain views are perfectly fast and this
-- file does nothing useful.

DO $$
DECLARE
    has_ts boolean;
BEGIN
    SELECT EXISTS (SELECT 1 FROM pg_available_extensions
                   WHERE name = 'timescaledb') INTO has_ts;
    IF NOT has_ts THEN
        RAISE NOTICE 'TimescaleDB not available -- staying on plain tables and views. This is fine.';
        RETURN;
    END IF;

    CREATE EXTENSION IF NOT EXISTS timescaledb;

    -- Converting an existing table is safe and keeps its rows.
    IF NOT EXISTS (SELECT 1 FROM timescaledb_information.hypertables
                   WHERE hypertable_name = 'sample') THEN
        PERFORM create_hypertable('sample', 'ts',
                                  migrate_data => true,
                                  chunk_time_interval => INTERVAL '1 day');
    END IF;

    -- Swap the plain views for continuous aggregates of the same name.
    DROP VIEW IF EXISTS sample_1m CASCADE;
    DROP VIEW IF EXISTS sample_5m CASCADE;

    EXECUTE $v$
        CREATE MATERIALIZED VIEW IF NOT EXISTS sample_1m
        WITH (timescaledb.continuous) AS
        SELECT time_bucket('1 minute', ts) AS bucket, source,
               AVG(pv_w) AS pv_w, AVG(load_w) AS load_w,
               MAX(load_w) AS load_w_max, AVG(grid_w) AS grid_w,
               MAX(grid_w) AS grid_w_max, AVG(bat_w) AS bat_w,
               AVG(bat_v) AS bat_v, MIN(bat_v) AS bat_v_min,
               MAX(bat_v) AS bat_v_max, AVG(soc) AS soc,
               AVG(bus_v) AS bus_v, AVG(inv_temp) AS inv_temp,
               MAX(status) AS status, COUNT(*) AS n
        FROM sample GROUP BY 1, 2 WITH NO DATA $v$;

    EXECUTE $v$
        CREATE MATERIALIZED VIEW IF NOT EXISTS sample_5m
        WITH (timescaledb.continuous) AS
        SELECT time_bucket('5 minutes', ts) AS bucket, source,
               AVG(pv_w) AS pv_w, AVG(load_w) AS load_w,
               MAX(load_w) AS load_w_max, AVG(grid_w) AS grid_w,
               MAX(grid_w) AS grid_w_max, AVG(bat_w) AS bat_w,
               AVG(bat_v) AS bat_v, MIN(bat_v) AS bat_v_min,
               MAX(bat_v) AS bat_v_max, AVG(soc) AS soc,
               AVG(bus_v) AS bus_v, AVG(inv_temp) AS inv_temp,
               MAX(status) AS status, COUNT(*) AS n
        FROM sample GROUP BY 1, 2 WITH NO DATA $v$;

    PERFORM add_continuous_aggregate_policy('sample_1m',
        start_offset => INTERVAL '3 hours', end_offset => INTERVAL '1 minute',
        schedule_interval => INTERVAL '1 minute', if_not_exists => true);

    PERFORM add_continuous_aggregate_policy('sample_5m',
        start_offset => INTERVAL '1 day', end_offset => INTERVAL '5 minutes',
        schedule_interval => INTERVAL '5 minutes', if_not_exists => true);

    -- Only drop raw data once a finer source is actually running. At the
    -- 5-minute cloud rate the raw table IS the history, so this stays off
    -- until Modbus is live.
    IF current_setting('solar360.enable_retention', true) = 'on' THEN
        PERFORM add_retention_policy('sample', INTERVAL '7 days',
                                     if_not_exists => true);
    END IF;

    RAISE NOTICE 'TimescaleDB enabled: hypertable and continuous aggregates created.';
END
$$;
