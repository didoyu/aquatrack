"""Billing prediction (business rule 6): replicate the COWD tiered charge."""
import calendar
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

from monitoring.services.aggregation import liters_between
from monitoring.models import WaterReading

from .models import BillingForecast, RateSchedule, RateTier

TWO = Decimal("0.01")

# COWD 2025, 1/2-inch residential (paper section 3.2.2, rule 6)
DEFAULT_TIERS = [
    (0, 10, None),          # covered by minimum charge (handled separately)
    (10, 20, "30.55"),
    (20, 30, "31.85"),
    (30, 40, "33.65"),
    (40, None, "36.00"),
]


def ensure_default_schedule():
    schedule = RateSchedule.objects.filter(is_active=True).first()
    if schedule:
        return schedule
    schedule = RateSchedule.objects.create(
        name="COWD 2025 Residential (1/2 inch)", minimum_volume=Decimal("10"),
        minimum_charge=Decimal("218.40"), is_active=True)
    for lower, upper, rate in DEFAULT_TIERS[1:]:
        RateTier.objects.create(schedule=schedule, lower_bound=Decimal(lower),
                                upper_bound=None if upper is None else Decimal(upper),
                                rate_per_cubic_meter=Decimal(rate))
    return schedule


def get_active_schedule():
    schedule = RateSchedule.objects.prefetch_related("tiers").filter(is_active=True).first()
    if schedule is None:
        ensure_default_schedule()
        schedule = RateSchedule.objects.prefetch_related("tiers").get(is_active=True)
    return schedule


def calculate_bill(cubic_meters, schedule=None):
    """Return {'total', 'breakdown', ...} for a monthly consumption in cubic meters.

    <=10 cu.m -> minimum charge; each cu.m above a tier's lower bound is charged at that tier's rate.
    Examples from the paper: 10 -> 218.40, 15 -> 371.15, 27 -> 746.85.
    """
    schedule = schedule or get_active_schedule()
    cum = Decimal(str(max(cubic_meters, 0)))
    total = schedule.minimum_charge
    breakdown = [{"label": f"Minimum charge (first {schedule.minimum_volume:g} cu.m)",
                  "cubic_meters": float(min(cum, schedule.minimum_volume)),
                  "rate": None, "amount": float(schedule.minimum_charge)}]
    for tier in schedule.tiers.all():
        upper = tier.upper_bound if tier.upper_bound is not None else cum
        used = max(Decimal(0), min(cum, upper) - tier.lower_bound)
        if used <= 0:
            continue
        amount = (used * tier.rate_per_cubic_meter)
        total += amount
        label = (f"{tier.lower_bound:g}+ cu.m" if tier.upper_bound is None
                 else f"{tier.lower_bound + 1:g}-{tier.upper_bound:g} cu.m")
        breakdown.append({"label": label, "cubic_meters": float(used),
                          "rate": float(tier.rate_per_cubic_meter),
                          "amount": float(amount.quantize(TWO, ROUND_HALF_UP))})
    total = total.quantize(TWO, ROUND_HALF_UP)
    return {
        "cubic_meters": float(cum),
        "minimum_volume": float(schedule.minimum_volume),
        "total": total,
        "cost_per_cubic_meter": float((total / cum).quantize(TWO)) if cum > 0 else None,
        "schedule": schedule.name,
        "breakdown": breakdown,
    }


def month_bounds(day):
    start = timezone.make_aware(datetime(day.year, day.month, 1))
    last = calendar.monthrange(day.year, day.month)[1]
    end = start + timedelta(days=last)
    return start, end, last


def predict_monthly_with_model(household):
    """Hook for the deployed forecasting model (best of LSTM/GRU/ARIMA). Return cu.m or None."""
    return None


def pressure_leak_signal(household, now):
    recent_start = now - timedelta(hours=1)
    baseline_filter = Q(timestamp__lt=recent_start, is_anomalous=False)
    recent_filter = Q(timestamp__gte=recent_start)
    readings = WaterReading.objects.filter(
        household=household,
        timestamp__gte=recent_start - timedelta(days=7),
        timestamp__lt=now,
        pressure_level__isnull=False,
        flow_rate__gt=0,
    ).aggregate(
        baseline_average=Avg("pressure_level", filter=baseline_filter),
        baseline_count=Count("id", filter=baseline_filter),
        recent_average=Avg("pressure_level", filter=recent_filter),
        recent_count=Count("id", filter=recent_filter),
    )

    if (readings["baseline_count"] < 3 or readings["recent_count"] < 3
            or not readings["baseline_average"]):
        return None

    drop_fraction = (
        readings["baseline_average"] - readings["recent_average"]
    ) / readings["baseline_average"]
    return {
        "possible_leak": drop_fraction >= settings.AQUATRACK["ACTIVE_BREACH_PRESSURE_DROP"],
        "drop_percent": round(max(drop_fraction, 0.0) * 100, 1),
    }


def forecast_month(household, persist=True, now=None, *, consumption=None):
    """Project this month's consumption and bill.

    Default method ('run_rate'): consumption so far + average daily use of the last 7 days
    x remaining days. Swap in the ML forecast via predict_monthly_with_model()."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    start, end, days_in_month = month_bounds(today)
    # The dashboard supplies both totals from its window ending at this same instant.
    consumed_cum = (consumption[0] if consumption is not None else liters_between(household, start, now)) / 1000.0

    model_pred = predict_monthly_with_model(household)
    if model_pred is not None:
        method, projected = "ml_model", model_pred
    else:
        method = "run_rate"
        recent_liters = (consumption[1] if consumption is not None
                         else liters_between(household, now - timedelta(days=7), now))
        first_seen = (WaterReading.objects.filter(household=household).order_by("timestamp")
                      .values_list("timestamp", flat=True).first())
        span_days = 7.0
        if first_seen and (now - first_seen) < timedelta(days=7):
            span_days = max((now - first_seen).total_seconds() / 86400.0, 1 / 24)
        daily_cum = (recent_liters / 1000.0) / span_days
        elapsed = (now - start).total_seconds() / 86400.0
        remaining_days = max(days_in_month - elapsed, 0)
        projected = consumed_cum + daily_cum * remaining_days

    schedule = get_active_schedule()
    current_bill = calculate_bill(consumed_cum, schedule)
    bill = calculate_bill(projected, schedule)
    pressure_signal = pressure_leak_signal(household, now)
    flow_stats = WaterReading.objects.filter(
        household=household, timestamp__gte=start, timestamp__lt=end
    ).aggregate(total=Sum("flow_rate"), count=Count("id"))
    avg_flow = (flow_stats["total"] or 0.0) / flow_stats["count"] if flow_stats["count"] else 0.0

    result = {
        "forecast_month": start.date().replace(day=1),
        "consumed_to_date": round(consumed_cum, 3),
        "minimum_charge_volume": current_bill["minimum_volume"],
        "current_bill": current_bill["total"],
        "current_bill_breakdown": current_bill["breakdown"],
        "predicted_consumption": round(projected, 3),
        "predicted_bill": bill["total"],
        "average_flow_rate": round(avg_flow, 3),
        "method": method,
        "cost_per_cubic_meter": bill["cost_per_cubic_meter"],
        "pressure_signal": pressure_signal,
        "breakdown": bill["breakdown"],
        "schedule": bill["schedule"],
    }
    if persist:
        BillingForecast.objects.update_or_create(
            household=household, forecast_month=result["forecast_month"], generated_on=today,
            defaults={"consumed_to_date": result["consumed_to_date"],
                      "predicted_consumption": result["predicted_consumption"],
                      "predicted_bill": result["predicted_bill"],
                      "average_flow_rate": result["average_flow_rate"], "method": method})
    return result


def finalize_previous_month(household, now=None):
    """After month end, store the actual consumption/bill on that month's forecasts (for accuracy metrics)."""
    now = now or timezone.now()
    this_start, _, _ = month_bounds(timezone.localdate(now))
    pending = BillingForecast.objects.filter(household=household, forecast_month__lt=this_start.date(),
                                             actual_bill__isnull=True)
    for month in set(pending.values_list("forecast_month", flat=True)):
        start, end, _ = month_bounds(month)
        actual = liters_between(household, start, end) / 1000.0
        pending.filter(forecast_month=month).update(
            actual_consumption=round(actual, 3), actual_bill=calculate_bill(actual)["total"])
