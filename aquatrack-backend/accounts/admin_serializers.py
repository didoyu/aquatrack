from django.contrib.auth import get_user_model
from rest_framework import serializers

from monitoring.models import Household

User = get_user_model()


class AdminHouseholdSerializer(serializers.ModelSerializer):
    class Meta:
        model = Household
        fields = ("id", "name", "address", "zone", "barangay", "municipality", "province", "created_at")


class AdminUserSerializer(serializers.ModelSerializer):
    households = AdminHouseholdSerializer(many=True, read_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name", "phone_number", "role",
                  "is_superuser", "is_active", "date_joined", "households")
