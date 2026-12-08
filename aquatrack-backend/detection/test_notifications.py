import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from detection.models import AlertNotification
from detection.notifications import deliver_alert_notifications, send_push_notification
from detection.services import create_alert
from monitoring.models import Household


class AlertDeliveryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="alerts@example.com", password="test-password")
        self.household = Household.objects.create(owner=self.user, name="Test home")

    @patch("detection.notifications.send_alert_email")
    @patch("detection.notifications.send_push_notification")
    def test_push_is_always_sent_and_email_only_in_away_mode(self, send_push, send_email):
        alert = AlertNotification.objects.create(
            household=self.household,
            alert_type=AlertNotification.AlertType.STAGE1,
            severity=AlertNotification.Severity.WARNING,
            message="Possible leak.",
        )

        deliver_alert_notifications(alert.pk)

        send_push.assert_called_once_with(alert, [])
        send_email.assert_not_called()

        self.user.away_mode = True
        self.user.save(update_fields=["away_mode"])
        send_push.reset_mock()
        deliver_alert_notifications(alert.pk)

        send_push.assert_called_once_with(alert, [])
        send_email.assert_called_once_with(alert, self.user.email)

    @patch("detection.services.deliver_alert_notifications")
    def test_delivery_is_scheduled_only_after_transaction_commit(self, deliver):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            alert = create_alert(
                self.household,
                None,
                AlertNotification.AlertType.STAGE1,
                AlertNotification.Severity.WARNING,
                "Possible leak.",
            )

        self.assertEqual(len(callbacks), 1)
        deliver.assert_called_once_with(alert.pk)

    @patch("detection.notifications.urlopen")
    def test_push_uses_versioned_android_notification_channel(self, urlopen):
        alert = AlertNotification.objects.create(
            household=self.household,
            alert_type=AlertNotification.AlertType.STAGE1,
            severity=AlertNotification.Severity.WARNING,
            message="Possible leak.",
        )
        urlopen.return_value.__enter__.return_value.read.return_value = (
            b'{"data":[{"status":"ok"}]}'
        )

        send_push_notification(alert, ["ExponentPushToken[test]"])

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload[0]["channelId"], "alerts-v2")
