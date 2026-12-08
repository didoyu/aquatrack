from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import PushToken


class PushTokenApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="push@example.com", password="test-password")
        self.other_user = get_user_model().objects.create_user(
            email="other-push@example.com", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.token = "ExponentPushToken[device-token]"

    def test_authenticated_user_can_register_and_remove_own_token(self):
        response = self.client.post(
            "/api/push-tokens/",
            {"token": self.token, "platform": "android"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(PushToken.objects.filter(
            user=self.user, token=self.token, platform="android").exists())

        repeated = self.client.post(
            "/api/push-tokens/",
            {"token": self.token, "platform": "android"},
            format="json",
        )
        self.assertEqual(repeated.status_code, 201)
        self.assertEqual(PushToken.objects.filter(token=self.token).count(), 1)

        response = self.client.delete("/api/push-tokens/", {"token": self.token}, format="json")

        self.assertEqual(response.status_code, 204, response.data)
        self.assertFalse(PushToken.objects.filter(token=self.token).exists())

    def test_user_cannot_remove_another_users_token(self):
        token = PushToken.objects.create(user=self.other_user, token=self.token)

        response = self.client.delete("/api/push-tokens/", {"token": self.token}, format="json")

        self.assertEqual(response.status_code, 204, response.data)
        self.assertTrue(PushToken.objects.filter(pk=token.pk, user=self.other_user).exists())
