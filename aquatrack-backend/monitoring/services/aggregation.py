"""Business rule 2: daily / weekly / monthly consumption summaries."""
from datetime import datetime, timedelta

from django.db import DEFAULT_DB_ALIAS, connections
from django.db.models import Avg, Max
from django.utils import timezone

from monitoring.models import ConsumptionSummary, WaterReading


def liters_between(household, start, end):
    return liters_since(household, (start,), end)[0]


def liters_since(household, starts, end):
    """Compute overlapping [start, end) totals with one window over their union."""
    db = connections[household._state.db or DEFAULT_DB_ALIAS]
    table = db.ops.quote_name(WaterReading._meta.db_table)
    adapt = db.ops.adapt_datetimefield_value
    earliest = adapt(min(starts))
    # water_volume is NOT NULL and (sensor_id, timestamp) is unique. COALESCE
    # evaluates the indexed boundary lookup only for each partition's first row.
    # Keep it in the window SELECT so the CASE cannot repeat that lookup.
    sums = ", ".join(
        "COALESCE(SUM(liters) FILTER (WHERE timestamp >= %s), 0.0)" for _ in starts
    )
    sql = f"""
        WITH samples AS (
            SELECT r.timestamp, r.flow_rate, r.sampling_interval, r.water_volume,
                   COALESCE(
                       LAG(r.water_volume) OVER (PARTITION BY r.sensor_id ORDER BY r.timestamp),
                       (SELECT p.water_volume FROM {table} p
                        WHERE p.household_id = %s AND p.sensor_id = r.sensor_id
                          AND p.timestamp < %s
                        ORDER BY p.timestamp DESC LIMIT 1)
                   ) AS previous_volume
            FROM {table} r
            WHERE r.household_id = %s AND r.timestamp >= %s AND r.timestamp < %s
        ), deltas AS (
            SELECT timestamp, CASE
                WHEN water_volume - previous_volume > 0 THEN water_volume - previous_volume
                ELSE flow_rate * sampling_interval / 60.0
            END AS liters
            FROM samples
        )
        SELECT {sums} FROM deltas
    """
    params = [household.pk, earliest, household.pk, earliest, adapt(end), *map(adapt, starts)]
    with db.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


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
