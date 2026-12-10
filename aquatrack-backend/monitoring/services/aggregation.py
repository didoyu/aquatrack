"""Business rule 2: daily / weekly / monthly consumption summaries."""
from datetime import datetime, timedelta

from django.db import DEFAULT_DB_ALIAS, connections
from django.db.models import Avg, Max
from django.utils import timezone

from monitoring.models import ConsumptionSummary, WaterReading


def liters_between(household, start, end):
    db = connections[household._state.db or DEFAULT_DB_ALIAS]
    quote = db.ops.quote_name
    table = quote(WaterReading._meta.db_table)
    household_column = quote(WaterReading._meta.get_field("household").column)
    sensor_column = quote(WaterReading._meta.get_field("sensor").column)
    timestamp_column = quote(WaterReading._meta.get_field("timestamp").column)
    flow_column = quote(WaterReading._meta.get_field("flow_rate").column)
    interval_column = quote(WaterReading._meta.get_field("sampling_interval").column)
    volume_column = quote(WaterReading._meta.get_field("water_volume").column)
    start_value = db.ops.adapt_datetimefield_value(start)
    end_value = db.ops.adapt_datetimefield_value(end)

    query = f"""
        WITH interval_readings AS (
            SELECT {sensor_column} AS sensor_id,
                   {timestamp_column} AS timestamp,
                   {flow_column} AS flow_rate,
                   {interval_column} AS sampling_interval,
                   {volume_column} AS water_volume
            FROM {table}
            WHERE {household_column} = %s
              AND {timestamp_column} >= %s
              AND {timestamp_column} < %s
        ),
        prior_timestamps AS (
            SELECT {sensor_column} AS sensor_id, MAX({timestamp_column}) AS timestamp
            FROM {table}
            WHERE {household_column} = %s
              AND {timestamp_column} < %s
            GROUP BY {sensor_column}
        ),
        prior_readings AS (
            SELECT r.{sensor_column} AS sensor_id,
                   r.{timestamp_column} AS timestamp,
                   r.{flow_column} AS flow_rate,
                   r.{interval_column} AS sampling_interval,
                   r.{volume_column} AS water_volume
            FROM {table} AS r
            INNER JOIN prior_timestamps AS p
                ON r.{sensor_column} = p.sensor_id
               AND r.{timestamp_column} = p.timestamp
            WHERE r.{household_column} = %s
        ),
        selected_readings AS (
            SELECT sensor_id, timestamp, flow_rate, sampling_interval, water_volume
            FROM prior_readings
            UNION ALL
            SELECT sensor_id, timestamp, flow_rate, sampling_interval, water_volume
            FROM interval_readings
        ),
        deltas AS (
            SELECT timestamp, flow_rate, sampling_interval, water_volume,
                   LAG(water_volume) OVER (
                       PARTITION BY sensor_id ORDER BY timestamp
                   ) AS previous_volume
            FROM selected_readings
        )
        SELECT COALESCE(SUM(
            CASE
                WHEN previous_volume IS NULL
                    THEN flow_rate * sampling_interval / 60.0
                WHEN water_volume - previous_volume > 0
                    THEN water_volume - previous_volume
                ELSE flow_rate * sampling_interval / 60.0
            END
        ), 0.0)
        FROM deltas
        WHERE timestamp >= %s AND timestamp < %s
    """
    params = [
        household.pk, start_value, end_value,
        household.pk, start_value, household.pk,
        start_value, end_value,
    ]
    with db.cursor() as cursor:
        cursor.execute(query, params)
        return cursor.fetchone()[0] or 0.0


def period_bounds(period_type, day):
    """Return aware (start, end) for the period containing local date `day`."""
    if period_type == "daily":
        first, nxt = day, day + timedelta(days=1)
    elif period_type == "weekly":  # ISO week, Monday start
        first = day - timedelta(days=day.weekday())
        nxt = first + timedelta(days=7)
    else:  # monthly
        first = day.replace(day=1)
        nxt = (first.replace(year=first.year + 1, month=1) if first.month == 12
               else first.replace(month=first.month + 1))
    make = lambda d: timezone.make_aware(datetime(d.year, d.month, d.day))
    return make(first), make(nxt)


def rebuild_summary(household, period_type, day):
    start, end = period_bounds(period_type, day)
    readings = WaterReading.objects.filter(household=household, timestamp__gte=start, timestamp__lt=end)
    agg = readings.aggregate(avg=Avg("flow_rate"), peak=Max("flow_rate"))
    count = readings.count()
    obj, _ = ConsumptionSummary.objects.update_or_create(
        household=household, period_type=period_type, period_start=start,
        defaults={"period_end": end, "total_consumption": liters_between(household, start, end),
                  "average_flow_rate": agg["avg"] or 0.0, "peak_flow_rate": agg["peak"] or 0.0,
                  "reading_count": count})
    return obj


def rebuild_for_timestamps(household, timestamps):
    """Rebuild every summary touched by a set of reading timestamps."""
    days = {timezone.localdate(ts) for ts in timestamps}
    seen = set()
    for day in days:
        for period in ("daily", "weekly", "monthly"):
            start, _ = period_bounds(period, day)
            if (period, start) in seen:
                continue
            seen.add((period, start))
            rebuild_summary(household, period, day)
