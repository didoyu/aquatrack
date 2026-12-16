import hashlib
import hmac
from secrets import token_urlsafe

from django.contrib.auth import get_user_model
from django.test import TestCase

from monitoring.models import Device, Household


class HubProofTests(TestCase):
    def test_challenge(self):
        owner = get_user_model().objects.create_user(email="hub@example.com")
        home = Household.objects.create(owner=owner, name="Home")
        device = Device(household=home, device_name="Sensor")
        raw = device.generate_key()
        device.save()
        verifier = hashlib.sha256(raw.encode()).digest()
        nonce = "ab" * 16

        def sign(prefix):
            return hmac.new(verifier, (prefix + nonce).encode(), hashlib.sha256).hexdigest()

        def probe(value):
            return self.client.get("/api/ingest/proof/", HTTP_X_AQUA_CHALLENGE=value)

        header = verifier.hex()[:16] + ":" + nonce + ":" + sign("probe:")
        result = probe(header)
        self.assertEqual(result.content.decode(), sign("hub:"))
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(probe(header.replace(nonce, "cd"*16)).status_code, 403)
        self.assertEqual(probe(header[:-64] + sign("hub:")).status_code, 403)
        self.assertEqual(probe(token_urlsafe(32)).status_code, 400)
        self.assertEqual(self.client.post("/api/ingest/proof/").status_code, 405)
        self.assertEqual(self.client.post("/api/ingest/heartbeat/", HTTP_X_AQUA_CHALLENGE=header).status_code, 401)
        self.assertEqual(self.client.post("/api/ingest/heartbeat/", {"firmware_version": "1.2.0"},
                                          HTTP_X_DEVICE_KEY=raw).status_code, 200)
        device.generate_key()
        device.save()
        self.assertEqual(probe(header).status_code, 403)
