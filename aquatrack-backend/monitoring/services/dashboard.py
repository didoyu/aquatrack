"""Data for the Dashboard screen (Fig. 14): flow rate, daily consumption, max daily, avg hourly."""
from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Max
from django.utils import timezone

from detection.models import AlertNotification, LeakDetection
from detection.services import open_event
from monitoring.models import ConsumptionSummary, WaterReading
from monitoring.services.aggregation import liters_since
from monitoring.services.device_status import prefetch_sensor_status_data


def build_dashboard(household):
    from billing.services import forecast_month  # local import avoids a circular dependency

    now = timezone.now()
    today = timezone.localdate(now)
    day_start = timezone.make_aware(datetime(today.year, today.month, today.day))
    month_start = day_start.replace(day=1)

    offline_cutoff = now - timedelta(minutes=settings.AQUATRACK["DEVICE_OFFLINE_MINUTES"])
    latest = WaterReading.objects.filter(
        household=household, timestamp__lte=now,
    ).order_by("-timestamp").first()
    is_live = latest is not None and latest.timestamp >= offline_cutoff
    today_liters, month_liters, recent_liters = liters_since(
        household, (day_start, month_start, now - timedelta(days=7)), now)
    max_daily = (ConsumptionSummary.objects.filter(household=household, period_type="daily",
                                                   period_start__gte=month_start)
                 .aggregate(m=Max("total_consumption"))["m"] or 0.0)
    max_daily = max(max_daily, today_liters)
    hours_elapsed = max((now - day_start).total_seconds() / 3600.0, 1 / 60)

    event = open_event(household)
    devices = [{
        "id": device.id,
        "name": device.device_name,
        "status": device.effective_status,
        "last_seen": device.last_seen,
        "sensors": [{
            "id": sensor.id,
            "sensor_type": sensor.sensor_type,
            "connection_status": sensor.connection_status,
        } for sensor in device.sensors.all()],
    } for device in household.devices.prefetch_related(prefetch_sensor_status_data())]
    projection = forecast_month(household, persist=False, now=now,
                                consumption=(month_liters, recent_liters))

    return {
        "household": {"id": household.id, "name": household.name},
        "current_flow_rate": latest.flow_rate if is_live else 0.0,
        "current_pressure": latest.pressure_level if is_live else 0.0,
        "current_water_volume_liters": latest.water_volume if latest else None,
        "last_reading_at": latest.timestamp if latest else None,
        "today_consumption_liters": round(today_liters, 2),
        "max_daily_consumption_liters": round(max_daily, 2),
        "average_hourly_usage_liters": round(today_liters / hours_elapsed, 2),
        "devices": devices,
        "active_leak": None if event is None else {
            "id": event.id, "stage": event.stage, "status": event.status,
            "detected_at": event.detected_at, "duration_hours": event.duration_hours,
            "category": event.category},
        "unread_alerts": AlertNotification.objects.filter(household=household, is_read=False).count(),
        "month_to_date_consumption_cubic_meters": projection["consumed_to_date"],
        "minimum_charge_volume_cubic_meters": projection["minimum_charge_volume"],
        "current_bill": projection["current_bill"],
        "projected_bill": projection["predicted_bill"],
        "projected_consumption_cubic_meters": projection["predicted_consumption"],
    }
