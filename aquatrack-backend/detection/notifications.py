import json
import logging
import smtplib
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import send_mail

from detection.models import AlertNotification
from monitoring.models import PushToken

logger = logging.getLogger(__name__)
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
ANDROID_ALERT_CHANNEL_ID = "alerts-v2"


def deliver_alert_notifications(alert_id):
    alert = AlertNotification.objects.select_related("household__owner").get(pk=alert_id)
    owner = alert.household.owner
    tokens = list(PushToken.objects.filter(user=owner).values_list("token", flat=True))
    send_push_notification(alert, tokens)
    if owner.away_mode:
        send_alert_email(alert, owner.email)


def send_push_notification(alert, tokens):
    if not tokens:
        logger.warning("No registered push tokens for AquaTrack alert %s", alert.pk)
        return

    message = {
        "title": f"AquaTrack {alert.severity.title()} alert",
        "body": alert.message[:500],
        "data": {"alertId": alert.pk, "householdId": alert.household_id},
        "sound": "default",
        "channelId": ANDROID_ALERT_CHANNEL_ID,
        "priority": "high" if alert.severity == AlertNotification.Severity.CRITICAL else "default",
    }

    for start in range(0, len(tokens), 100):
        batch = [dict(message, to=token) for token in tokens[start:start + 100]]
        request = Request(
            EXPO_PUSH_URL,
            data=json.dumps(batch).encode("utf-8"),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, OSError, ValueError):
            logger.exception("Could not deliver AquaTrack push notification for alert %s", alert.pk)
            continue

        tickets = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(tickets, list):
            logger.error("Expo returned an invalid push response for alert %s", alert.pk)
            continue
        for token, ticket in zip(tokens[start:start + 100], tickets):
            if not isinstance(ticket, dict) or ticket.get("status") != "error":
                continue
            details = ticket.get("details") or {}
            logger.error("Expo push failed for alert %s: %s", alert.pk, ticket.get("message"))
            if isinstance(details, dict) and details.get("error") == "DeviceNotRegistered":
                PushToken.objects.filter(user=alert.household.owner, token=token).delete()


def send_alert_email(alert, recipient):
    subject = f"AquaTrack {alert.severity} alert: {alert.get_alert_type_display()}"
    body = (
        f"Hello,\n\n{alert.message}\n\n"
        f"Household: {alert.household.name}\n"
        f"Alert type: {alert.get_alert_type_display()}\n"
        f"Severity: {alert.severity.title()}\n"
    )
    try:
        sent = send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [recipient],
            fail_silently=False,
        )
    except (ImproperlyConfigured, OSError, smtplib.SMTPException, ValueError):
        logger.exception("Could not email AquaTrack alert %s to %s", alert.pk, recipient)
        return
    if sent != 1:
        logger.error("Email backend did not send AquaTrack alert %s to %s", alert.pk, recipient)
