from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Case, F, FloatField, OuterRef, Subquery, Sum, When
from django.test import TestCase
from django.utils import timezone

from monitoring.models import Device, Household, Sensor, WaterReading
from monitoring.services import aggregation


def reference_liters(household, start, end):
    """Pre-window calculation from 537e9a8, for equivalence tests only."""
    prior = WaterReading.objects.filter(
        household=OuterRef("household"), sensor_id=OuterRef("sensor_id"),
        timestamp__lt=OuterRef("timestamp")).order_by("-timestamp")
    estimate = F("flow_rate") * F("sampling_interval") / 60.0
    readings = WaterReading.objects.filter(
        household=household, timestamp__gte=start, timestamp__lt=end
    ).annotate(previous=Subquery(prior.values("water_volume")[:1])).annotate(
        delta=F("water_volume") - F("previous"))
    return readings.aggregate(total=Sum(Case(
        When(previous__isnull=True, then=estimate),
        When(delta__gt=0, then=F("delta")), default=estimate, output_field=FloatField()
    )))["total"] or 0.0


def fixture():
    owner = get_user_model().objects.create_user(email="meter@example.com")
    home = Household.objects.create(owner=owner, name="Meter test")
    device = Device(household=home, device_name="Meter")
    device.generate_key()
    device.save()
    return home, Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)


class ConsumptionTests(TestCase):
    def test_overlapping_ranges_with_simultaneous_sensors(self):
        home, a = fixture()
        device = Device(household=home, device_name="Second")
        device.generate_key()
        device.save()
        b = Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW)
        other = Household.objects.create(owner=get_user_model().objects.create_user(
            email="neighbor@example.com"), name="Neighbor")
        midnight = timezone.make_aware(datetime(2026, 2, 1))
        for sensor, minute, volume, household in (
            (a, -10, 50, home), (a, -2, 5000, other), (a, -1, 54, home),
            (a, 0, 59, home), (b, 0, 900, home), (a, 1, 2, home),
            (b, 1, 901, home), (a, 2, 999, home),
        ):
            WaterReading.objects.create(sensor=sensor, household=household,
                                        timestamp=midnight + timedelta(minutes=minute),
                                        water_volume=volume, flow_rate=6, sampling_interval=10)
        starts = [midnight + timedelta(minutes=m) for m in (-1, 0, 1)]
        end = midnight + timedelta(minutes=2)
        self.assertEqual(aggregation.liters_since(home, starts, end), (12, 8, 2))
        for start in starts:
            self.assertEqual(aggregation.liters_between(home, start, end),
                             reference_liters(home, start, end))

    def test_boundaries_and_resets(self):
        home, sensor = fixture()
        start = timezone.make_aware(datetime(2026, 1, 1))
        for i, volume in enumerate([91, 100, 100, 0, 4, 2, 2, 17, 24]):
            WaterReading.objects.create(
                household=home, sensor=sensor, timestamp=start + timedelta(seconds=i - 1),
                flow_rate=i + 0.25, sampling_interval=5 + i, water_volume=volume)
        for left in (-2, -1, 0, 1, 3, 6, 20):
            for right in (0, 1, 3, 5, 8, 9):
                a, b = (start + timedelta(seconds=x) for x in (left, right))
                with self.subTest(left=left, right=right):
                    self.assertAlmostEqual(aggregation.liters_between(home, a, b),
                                           reference_liters(home, a, b))
        starts = [start + timedelta(seconds=i) for i in (-2, 0, 1, 4, 6)]
        end = start + timedelta(seconds=8)
        expected = [reference_liters(home, s, end) for s in starts]
        with self.assertNumQueries(1):
            totals = aggregation.liters_since(home, starts, end)
        for actual, target in zip(totals, expected):
            self.assertAlmostEqual(actual, target)
        with self.assertRaises(IntegrityError), transaction.atomic():
            WaterReading.objects.create(household=home, sensor=sensor, timestamp=start, flow_rate=1)
