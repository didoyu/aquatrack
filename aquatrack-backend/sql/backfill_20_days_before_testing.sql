-- Replace the verified 20-day synthetic backfill before the first live reading.
-- Synthetic samples use the ESP32's 5-second cadence and realistic household-use runs.
-- The preflight aborts if the historical range differs from the original or updated batch.
BEGIN;

DO $preflight$
DECLARE
    household_key BIGINT := 1;
    sensor_key BIGINT := 1;
    anchor_ts TIMESTAMPTZ := TIMESTAMPTZ '2026-12-05 01:54:07.379698+00';
    start_ts TIMESTAMPTZ := anchor_ts - INTERVAL '20 days';
    row_count BIGINT;
    unexpected_count BIGINT;
    created_at_count BIGINT;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM monitoring_waterreading
        WHERE household_id = household_key
          AND sensor_id = sensor_key
          AND timestamp = anchor_ts
    ) THEN
        RAISE EXCEPTION 'Expected first live reading is missing; backfill was not changed';
    END IF;

    SELECT COUNT(*)
    INTO row_count
    FROM monitoring_waterreading
    WHERE household_id = household_key
      AND sensor_id = sensor_key
      AND timestamp >= start_ts
      AND timestamp < anchor_ts;

    IF row_count NOT IN (0, 28800, 345600) THEN
        RAISE EXCEPTION 'Unexpected row count in synthetic range: %; refusing to replace data', row_count;
    END IF;

    IF row_count = 28800 THEN
        SELECT COUNT(*)
        INTO unexpected_count
        FROM monitoring_waterreading
        WHERE household_id = household_key
          AND sensor_id = sensor_key
          AND timestamp >= start_ts
          AND timestamp < anchor_ts
          AND (
              sampling_interval <> 60
              OR water_volume <> 0
              OR leak_label IS NOT NULL
              OR is_anomalous
              OR edge_flag
          );

        SELECT COUNT(DISTINCT created_at)
        INTO created_at_count
        FROM monitoring_waterreading
        WHERE household_id = household_key
          AND sensor_id = sensor_key
          AND timestamp >= start_ts
          AND timestamp < anchor_ts;

        IF unexpected_count <> 0 OR created_at_count <> 1 THEN
            RAISE EXCEPTION 'Historical rows do not match the original synthetic batch; refusing to replace data';
        END IF;
    ELSIF row_count = 345600 THEN
        SELECT COUNT(*)
        INTO unexpected_count
        FROM monitoring_waterreading
        WHERE household_id = household_key
          AND sensor_id = sensor_key
          AND timestamp >= start_ts
          AND timestamp < anchor_ts
          AND (
              sampling_interval <> 5
              OR leak_label IS NOT NULL
              OR is_anomalous
              OR edge_flag
          );

        SELECT COUNT(DISTINCT created_at)
        INTO created_at_count
        FROM monitoring_waterreading
        WHERE household_id = household_key
          AND sensor_id = sensor_key
          AND timestamp >= start_ts
          AND timestamp < anchor_ts;

        IF unexpected_count <> 0 OR created_at_count <> 1 THEN
            RAISE EXCEPTION 'Existing 5-second rows do not match the synthetic batch; refusing to replace data';
        END IF;
    END IF;
END
$preflight$;

DELETE FROM monitoring_waterreading
WHERE household_id = 1
  AND sensor_id = 1
  AND timestamp >= TIMESTAMPTZ '2026-12-05 01:54:07.379698+00' - INTERVAL '20 days'
  AND timestamp < TIMESTAMPTZ '2026-12-05 01:54:07.379698+00'
  AND sampling_interval = 60;

WITH
settings AS MATERIALIZED (
    SELECT
        1::bigint AS household_id,
        1::bigint AS sensor_id,
        TIMESTAMPTZ '2026-12-05 01:54:07.379698+00' AS anchor_ts
),
params AS MATERIALIZED (
    SELECT
        s.household_id,
        s.sensor_id,
        s.anchor_ts,
        s.anchor_ts - INTERVAL '20 days' AS start_ts,
        COALESCE((
            SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY pressure_level)
            FROM monitoring_waterreading
            WHERE sensor_id = s.sensor_id
              AND household_id = s.household_id
              AND timestamp >= s.anchor_ts
              AND flow_rate <= 0.05
              AND pressure_level IS NOT NULL
              AND pressure_level > 0
        ), 6.5)::double precision AS baseline_pressure
    FROM settings s
    WHERE EXISTS (
        SELECT 1
        FROM monitoring_waterreading
        WHERE household_id = s.household_id
          AND sensor_id = s.sensor_id
          AND timestamp = s.anchor_ts
    )
),
daily_pattern AS MATERIALIZED (
    SELECT
        days.local_day::date AS local_day,
        random() < 0.85 AS morning_shower_on,
        360 + floor(random() * 150)::integer AS morning_shower_start,
        8 + floor(random() * 7)::integer AS morning_shower_duration,
        4.0 + random() * 2.2 AS morning_shower_flow,
        random() < 0.30 AS evening_shower_on,
        1140 + floor(random() * 120)::integer AS evening_shower_start,
        7 + floor(random() * 7)::integer AS evening_shower_duration,
        3.8 + random() * 2.0 AS evening_shower_flow,
        random() < 0.45 AS breakfast_dishes_on,
        420 + floor(random() * 120)::integer AS breakfast_dishes_start,
        4 + floor(random() * 6)::integer AS breakfast_dishes_duration,
        2.0 + random() * 1.4 AS breakfast_dishes_flow,
        random() < 0.75 AS dinner_dishes_on,
        1110 + floor(random() * 120)::integer AS dinner_dishes_start,
        5 + floor(random() * 7)::integer AS dinner_dishes_duration,
        2.0 + random() * 1.4 AS dinner_dishes_flow,
        random() < 0.35 AS laundry_on,
        510 + floor(random() * 360)::integer AS laundry_start,
        2 + floor(random() * 4)::integer AS laundry_fill_duration,
        4.5 + random() * 2.0 AS laundry_flow
    FROM params p
    CROSS JOIN LATERAL generate_series(
        ((p.start_ts AT TIME ZONE 'Asia/Manila')::date)::timestamp,
        (((p.anchor_ts - INTERVAL '5 seconds') AT TIME ZONE 'Asia/Manila')::date)::timestamp,
        INTERVAL '1 day'
    ) AS days(local_day)
),
events AS MATERIALIZED (
    SELECT
        d.local_day,
        event.start_minute * 60 AS start_second,
        (event.start_minute + event.duration_minutes) * 60 AS end_second,
        event.flow_lpm
    FROM daily_pattern d
    CROSS JOIN LATERAL (VALUES
        (d.morning_shower_on, d.morning_shower_start, d.morning_shower_duration, d.morning_shower_flow),
        (d.evening_shower_on, d.evening_shower_start, d.evening_shower_duration, d.evening_shower_flow),
        (d.breakfast_dishes_on, d.breakfast_dishes_start, d.breakfast_dishes_duration, d.breakfast_dishes_flow),
        (d.dinner_dishes_on, d.dinner_dishes_start, d.dinner_dishes_duration, d.dinner_dishes_flow),
        (d.laundry_on, d.laundry_start, d.laundry_fill_duration, d.laundry_flow),
        (d.laundry_on, d.laundry_start + 55 + floor(random() * 40)::integer,
            d.laundry_fill_duration + 1, d.laundry_flow)
    ) AS event(enabled, start_minute, duration_minutes, flow_lpm)
    WHERE event.enabled
),
sample_times AS MATERIALIZED (
    SELECT
        p.sensor_id,
        p.household_id,
        p.baseline_pressure,
        p.start_ts + sample.sample_offset * INTERVAL '5 seconds' AS reading_ts
    FROM params p
    CROSS JOIN LATERAL generate_series(0, 345599) AS sample(sample_offset)
),
sample_clock AS MATERIALIZED (
    SELECT
        s.*,
        s.reading_ts AT TIME ZONE 'Asia/Manila' AS local_ts,
        EXTRACT(HOUR FROM (s.reading_ts AT TIME ZONE 'Asia/Manila'))::integer * 3600
            + EXTRACT(MINUTE FROM (s.reading_ts AT TIME ZONE 'Asia/Manila'))::integer * 60
            + EXTRACT(SECOND FROM (s.reading_ts AT TIME ZONE 'Asia/Manila')) AS second_of_day
    FROM sample_times s
),
flow_rows AS (
    SELECT
        s.sensor_id,
        s.household_id,
        s.reading_ts,
        s.baseline_pressure,
        COALESCE(SUM(e.flow_lpm * (0.9 + random() * 0.2)), 0.0)::double precision AS flow_lpm
    FROM sample_clock s
    LEFT JOIN events e
      ON e.local_day = s.local_ts::date
     AND s.second_of_day >= e.start_second
     AND s.second_of_day < e.end_second
    GROUP BY s.sensor_id, s.household_id, s.reading_ts, s.baseline_pressure
),
rounded_flows AS (
    SELECT
        sensor_id,
        household_id,
        reading_ts,
        baseline_pressure,
        round(flow_lpm::numeric, 3)::double precision AS flow_lpm
    FROM flow_rows
),
volume_rows AS (
    SELECT
        r.*,
        round(
            SUM((r.flow_lpm * 5.0 / 60.0)::numeric)
                OVER (ORDER BY r.reading_ts ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
            3
        )::double precision AS cumulative_liters
    FROM rounded_flows r
)
INSERT INTO monitoring_waterreading (
    sensor_id,
    household_id,
    timestamp,
    flow_rate,
    water_volume,
    pressure_level,
    sampling_interval,
    edge_flag,
    is_anomalous,
    leak_label,
    created_at
)
SELECT
    v.sensor_id,
    v.household_id,
    v.reading_ts,
    v.flow_lpm,
    v.cumulative_liters,
    GREATEST(
        0.0,
        round((v.baseline_pressure - v.flow_lpm * 0.75 + (random() - 0.5) * 0.6)::numeric, 2)
            ::double precision
    ),
    5,
    FALSE,
    FALSE,
    NULL,
    NOW()
FROM volume_rows v
ON CONFLICT (sensor_id, timestamp) DO NOTHING;

SELECT COUNT(*) AS synthetic_5_second_readings
FROM monitoring_waterreading
WHERE household_id = 1
  AND sensor_id = 1
  AND timestamp >= TIMESTAMPTZ '2026-12-05 01:54:07.379698+00' - INTERVAL '20 days'
  AND timestamp < TIMESTAMPTZ '2026-12-05 01:54:07.379698+00'
  AND sampling_interval = 5;

COMMIT;
