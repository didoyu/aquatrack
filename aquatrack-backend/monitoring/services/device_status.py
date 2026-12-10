from datetime import timedelta

from django.conf import settings
from django.db.models import Prefetch
from django.utils import timezone

from monitoring.models import Sensor, WaterReading


def prefetch_sensor_status_data():
    cutoff = timezone.now() - timedelta(
        minutes=settings.AQUATRACK["DEVICE_OFFLINE_MINUTES"]
    )
    recent_readings = WaterReading.objects.filter(
        timestamp__gte=cutoff
    ).order_by("-timestamp")
    sensors = Sensor.objects.select_related("device").prefetch_related(
        Prefetch(
            "readings",
            queryset=recent_readings,
            to_attr="_recent_status_readings",
        )
    )
    return Prefetch("sensors", queryset=sensors)
