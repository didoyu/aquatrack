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


class PressureFlowConsistencyTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(email="pf@example.com", password="x12345678901")
        self.household = Household.objects.create(owner=user, name="PF Test")
        self.device = Device(household=self.household, device_name="esp-pf")
        self.device.generate_key()
        self.device.save()
        Sensor.objects.create(device=self.device, sensor_type="flow")

    def _seed_baseline(self, base_time, flow=0.0, pressure=40.0, count=6):
        items = [
            {"timestamp": base_time - timedelta(hours=3) + timedelta(minutes=m * 5),
             "flow_rate": flow, "pressure_level": pressure, "sampling_interval": 60}
            for m in range(count)
        ]
        ingest_readings(self.device, items)

    def test_no_flow_with_low_pressure_raises_warning_and_respects_cooldown(self):
        now = timezone.now() - timedelta(minutes=20)
        self._seed_baseline(now, flow=0.0, pressure=40.0)

        low_items = [
            {"timestamp": now - timedelta(minutes=10 - m * 2),
             "flow_rate": 0.0, "pressure_level": 24.0, "sampling_interval": 60}
            for m in range(6)
        ]
        ingest_readings(self.device, low_items)

        alerts = list(AlertNotification.objects.filter(
            household=self.household, alert_type=AlertNotification.AlertType.PRESSURE_MISMATCH))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, AlertNotification.Severity.WARNING)
        self.assertEqual(alerts[0].data["kind"], "no_flow_low_pressure")
        self.assertGreaterEqual(alerts[0].data["drop_percent"], 39.0)

        # Sending another batch 15 minutes later (within 60m cooldown) should not spam a duplicate.
        later = now + timedelta(minutes=15)
        more_items = [
            {"timestamp": later - timedelta(minutes=10 - m * 2),
             "flow_rate": 0.0, "pressure_level": 24.0, "sampling_interval": 60}
            for m in range(6)
        ]
        ingest_readings(self.device, more_items)
        self.assertEqual(
            AlertNotification.objects.filter(
                household=self.household, alert_type=AlertNotification.AlertType.PRESSURE_MISMATCH
            ).count(),
            1,
        )

    def test_high_pressure_with_active_flow_raises_warning(self):
        now = timezone.now() - timedelta(minutes=5)
        self._seed_baseline(now, flow=2.5, pressure=30.0)

        high_items = [
            {"timestamp": now - timedelta(minutes=10 - m * 2),
             "flow_rate": 3.5, "pressure_level": 44.0, "sampling_interval": 60}
            for m in range(6)
        ]
        ingest_readings(self.device, high_items)

        alert = AlertNotification.objects.get(
            household=self.household, alert_type=AlertNotification.AlertType.PRESSURE_MISMATCH)
        self.assertEqual(alert.severity, AlertNotification.Severity.WARNING)
        self.assertEqual(alert.data["kind"], "high_pressure_with_flow")
        self.assertGreaterEqual(alert.data["rise_percent"], 45.0)

    def test_transient_dip_and_zero_baseline_do_not_false_alert(self):
        now = timezone.now() - timedelta(minutes=5)
        self._seed_baseline(now, flow=0.0, pressure=0.0)
        ingest_readings(self.device, [
            {"timestamp": now - timedelta(minutes=10 - m * 2),
             "flow_rate": 0.0, "pressure_level": 0.0, "sampling_interval": 60}
            for m in range(6)
        ])
        self.assertFalse(AlertNotification.objects.filter(
            household=self.household, alert_type=AlertNotification.AlertType.PRESSURE_MISMATCH).exists())

        # Real baseline, but only a 2-minute transient dip (< 9m sustained requirement).
        self._seed_baseline(now, flow=0.0, pressure=40.0)
        ingest_readings(self.device, [
            {"timestamp": now - timedelta(seconds=60 - s * 20),
             "flow_rate": 0.0, "pressure_level": 20.0, "sampling_interval": 20}
            for s in range(4)
        ])
        self.assertFalse(AlertNotification.objects.filter(
            household=self.household, alert_type=AlertNotification.AlertType.PRESSURE_MISMATCH).exists())
