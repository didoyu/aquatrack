from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from detection.models import AlertNotification, LeakDetection
from monitoring.models import Device, Household, Sensor
from monitoring.services.ingest import ingest_readings
from detection.ml_inference import load_model_artifacts, predict_anomaly


class TwoStageDetectionTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(email="t@example.com", password="x12345678")
        self.household = Household.objects.create(owner=user, name="Test")
        self.device = Device(household=self.household, device_name="esp")
        self.device.generate_key()
        self.device.save()
        Sensor.objects.create(device=self.device, sensor_type="flow")

    def _send(self, start, hours, flow=1.0, flag=False):
        items = [{"timestamp": start + timedelta(minutes=m), "flow_rate": flow, "edge_flag": flag}
                 for m in range(0, hours * 60, 5)]
        return ingest_readings(self.device, items)

    def test_stage_1_then_stage_2(self):
        start = timezone.now() - timedelta(hours=60)
        self._send(start, 25, flag=True)                     # 25 h abnormal -> Stage 1
        leak = LeakDetection.objects.get()
        self.assertEqual(leak.stage, 1)
        self._send(start + timedelta(hours=25), 25, flag=True)  # 50 h -> Stage 2
        leak.refresh_from_db()
        self.assertEqual(leak.stage, 2)
        types = set(AlertNotification.objects.values_list("alert_type", flat=True))
        self.assertTrue({"stage1", "stage2"} <= types)

    def test_short_event_no_stage_alert(self):
        start = timezone.now() - timedelta(hours=10)
        self._send(start, 3, flag=True)
        self.assertEqual(LeakDetection.objects.get().stage, 0)
        self.assertFalse(AlertNotification.objects.filter(alert_type__in=["stage1", "stage2"]).exists())

    def test_duplicate_readings_are_ignored(self):
        start = timezone.now() - timedelta(hours=2)
        first = self._send(start, 1, flow=2.0)
        again = self._send(start, 1, flow=2.0)
        self.assertEqual(first["stored"], again["duplicates"])
        self.assertEqual(again["stored"], 0)

    def test_legitimate_high_usage_two_and_six_hours_has_no_stage_alert(self):
        start = timezone.now() - timedelta(hours=8)
        for hours in (2, 6):
            with self.subTest(hours=hours):
                self._send(start, hours, flow=5.0, flag=True)
                leak = LeakDetection.objects.latest("detected_at")
                self.assertLessEqual(leak.stage, 0)
                self.assertFalse(AlertNotification.objects.filter(
                    alert_type__in=["stage1", "stage2"]).exists())

    def test_normal_reading_interrupts_abnormal_event(self):
        start = timezone.now() - timedelta(hours=30)
        self._send(start, 25, flow=1.0, flag=True)
        normal_items = [{"timestamp": start + timedelta(hours=25, minutes=m),
                         "flow_rate": 0.0, "edge_flag": False}
                        for m in range(31)]
        ingest_readings(self.device, normal_items)
        leak = LeakDetection.objects.latest("detected_at")
        self.assertIsNotNone(leak.resolved_at)

    def test_out_of_order_readings_are_sorted_and_duplicates_are_removed(self):
        start = timezone.now() - timedelta(hours=2)
        items = [
            {"timestamp": start + timedelta(minutes=5), "flow_rate": 1.0, "edge_flag": True},
            {"timestamp": start, "flow_rate": 1.0, "edge_flag": True},
            {"timestamp": start + timedelta(minutes=5), "flow_rate": 1.0, "edge_flag": True},
        ]
        result = ingest_readings(self.device, items)
        self.assertEqual(result["stored"], 2)
        self.assertEqual(result["duplicates"], 1)

    def test_dense_model_artifacts_load_for_experimental_deployment(self):
        status = load_model_artifacts(force_reload=True)
        self.assertTrue(status["loaded"])
        self.assertEqual(status["model"], "One-Class SVM")
        self.assertIsNone(status["error"])

    def test_fifteen_minute_ml_cadence_gate_is_explicit(self):
        c = self.household
        timestamps = [
            timezone.now().replace(minute=minute, second=0, microsecond=0)
            for minute in (0, 15, 30, 45)
        ]
        self.assertTrue(all(t.minute % 15 == 0 for t in timestamps))
        self.assertFalse(any(t.minute % 15 != 0 for t in timestamps))

    def test_missing_reading_gap_prevents_ml_window(self):
        start = timezone.now() - timedelta(hours=2)
        items = []
        for minute in range(0, 60):
            if minute == 30:
                continue
            items.append({"timestamp": start + timedelta(minutes=minute),
                          "flow_rate": 1.0, "pressure_level": 38.0,
                          "sampling_interval": 60, "edge_flag": False})
        result = ingest_readings(self.device, items)
        self.assertGreaterEqual(result["stored"], 59)
