"""Business rule 2: daily / weekly / monthly consumption summaries."""
from datetime import datetime, timedelta

from django.db.models import (
    Avg, Case, ExpressionWrapper, F, FloatField, Max, OuterRef, Subquery, Sum, When,
)
from django.utils import timezone

from monitoring.models import ConsumptionSummary, WaterReading


def liters_between(household, start, end):
    previous_reading = WaterReading.objects.filter(
        household=OuterRef("household"), sensor_id=OuterRef("sensor_id"),
        timestamp__lt=OuterRef("timestamp"),
    ).order_by("-timestamp")
    readings = (WaterReading.objects.filter(
        household=household, timestamp__gte=start, timestamp__lt=end
    ).annotate(
        previous_volume=Subquery(previous_reading.values("water_volume")[:1])
    ).annotate(
        estimated_liters=ExpressionWrapper(
            F("flow_rate") * F("sampling_interval") / 60.0, output_field=FloatField()),
        volume_delta=ExpressionWrapper(
            F("water_volume") - F("previous_volume"), output_field=FloatField()),
    ).annotate(
        consumption_liters=Case(
            When(previous_volume__isnull=True, then=F("estimated_liters")),
            When(volume_delta__gt=0, then=F("volume_delta")),
            default=F("estimated_liters"),
            output_field=FloatField(),
        )
    ))
    return readings.aggregate(total=Sum("consumption_liters"))["total"] or 0.0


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
