from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from monitoring.models import Household


class AdminUsersApiTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.homeowner = User.objects.create_user(
            email="homeowner@example.com",
            password="test-password",
            first_name="Aqua",
            last_name="Homeowner",
        )
        self.household = Household.objects.create(
            owner=self.homeowner,
            name="Home",
            zone="Zone 2",
            barangay="Barangay 1",
            municipality="Cagayan de Oro",
            province="Misamis Oriental",
        )
        self.legacy_admin = User.objects.create_user(
            email="role-admin@example.com", password="test-password", role="admin")
        self.superuser = User.objects.create_superuser(
            email="superuser@example.com", password="test-password")
        self.client = APIClient()

    def test_only_superusers_can_list_users_and_households(self):
        for user in (self.homeowner, self.legacy_admin):
            with self.subTest(user=user.email):
                self.client.force_authenticate(user)
                self.assertEqual(self.client.get("/api/auth/users/").status_code, 403)

        self.client.force_authenticate(self.superuser)
        response = self.client.get("/api/auth/users/")

        self.assertEqual(response.status_code, 200)
        homeowner = next(
            user for user in response.data["results"] if user["id"] == self.homeowner.id)
        self.assertEqual(homeowner["households"][0]["id"], self.household.id)
        self.assertEqual(homeowner["households"][0]["barangay"], "Barangay 1")
        self.assertNotIn("password", homeowner)
