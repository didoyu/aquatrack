from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from monitoring.models import Household, SystemLog


class AwayModeApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="homeowner@example.com", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_homeowner_can_read_and_update_away_mode(self):
        response = self.client.get("/api/auth/me/")
        self.assertFalse(response.data["away_mode"])

        response = self.client.patch("/api/auth/me/", {"away_mode": True}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["away_mode"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.away_mode)


class AdminUsersApiTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.homeowner = User.objects.create_user(
            email="homeowner@example.com", password="test-password",
            first_name="Aqua", last_name="Homeowner")
        self.household = Household.objects.create(
            owner=self.homeowner, name="Home", address="Cagayan de Oro")
        self.role_only_admin = User.objects.create_user(
            email="role-admin@example.com", password="test-password", role="admin")
        self.superuser = User.objects.create_superuser(
            email="admin@example.com", password="test-password")
        self.client = APIClient()

    def test_only_superusers_can_list_users_and_households(self):
        for user in (self.homeowner, self.role_only_admin):
            with self.subTest(user=user.email):
                self.client.force_authenticate(user)
                self.assertEqual(self.client.get("/api/auth/users/").status_code, 403)

        self.client.force_authenticate(self.superuser)
        response = self.client.get("/api/auth/users/")

        self.assertEqual(response.status_code, 200)
        homeowner = next(user for user in response.data["results"]
                         if user["id"] == self.homeowner.id)
        self.assertEqual(homeowner["email"], self.homeowner.email)
        self.assertEqual(homeowner["households"][0]["id"], self.household.id)
        self.assertNotIn("password", homeowner)


class RegistrationAddressTests(TestCase):
    def test_registration_rejects_short_passwords(self):
        response = APIClient().post("/api/auth/register/", {
            "email": "new-homeowner@example.com",
            "password": "short-pass",
            "first_name": "New",
            "last_name": "Homeowner",
        }, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)
        self.assertIn("12 characters", response.data["detail"])

    def test_registration_validation_errors_include_detail_message(self):
        response = APIClient().post("/api/auth/register/", {
            "email": "similar-owner@example.com",
            "password": "SimilarOwner12",
            "first_name": "SimilarOwner",
            "last_name": "Account",
        }, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("non_field_errors", response.data)
        self.assertIsInstance(response.data.get("detail"), str)
        self.assertIn("similar", response.data["detail"].lower())

    def test_registration_saves_separate_household_location_fields(self):
        response = APIClient().post("/api/auth/register/", {
            "email": "new-homeowner@example.com",
            "password": "AquaTrack-Register-938!",
            "first_name": "New",
            "last_name": "Homeowner",
            "household_name": "Family Home",
            "zone": "Zone 2",
            "barangay": "Barangay 1",
            "municipality": "Cagayan de Oro City",
            "province": "Misamis Oriental",
        }, format="json")

        self.assertEqual(response.status_code, 201)
        household = Household.objects.get(owner_id=response.data["user"]["id"])
        self.assertEqual(household.zone, "Zone 2")
        self.assertEqual(household.barangay, "Barangay 1")
        self.assertEqual(household.municipality, "Cagayan de Oro City")
        self.assertEqual(household.province, "Misamis Oriental")
        log = SystemLog.objects.get(source="auth", household=household)
        self.assertEqual(log.level, SystemLog.Level.INFO)
        self.assertEqual(log.message, f"New homeowner account registered (user #{response.data['user']['id']}).")

    def test_registration_capitalizes_name_initials(self):
        response = APIClient().post("/api/auth/register/", {
            "email": "new-homeowner@example.com",
            "password": "AquaTrack-Register-938!",
            "first_name": "dave",
            "last_name": "cailing",
        }, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["user"]["first_name"], "Dave")
        self.assertEqual(response.data["user"]["last_name"], "Cailing")


class PasswordPolicyTests(TestCase):
    def test_password_change_rejects_short_passwords(self):
        user = get_user_model().objects.create_user(
            email="password-owner@example.com", password="Current-Strong-123!")
        client = APIClient()
        client.force_authenticate(user)

        response = client.post("/api/auth/change-password/", {
            "old_password": "Current-Strong-123!",
            "new_password": "short-pass",
        }, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("new_password", response.data)


class AdminBrandingTests(TestCase):
    def test_admin_header_and_favicon_use_aquatrack_logo(self):
        admin = get_user_model().objects.create_superuser(
            email="admin-branding@example.com", password="test-password")
        self.client.force_login(admin)

        response = self.client.get("/admin/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "AquaTrack Administration")
        self.assertContains(response, 'src="/static/accounts/aquatrack-logo.png"')
        self.assertContains(response, 'rel="icon" type="image/png"')
