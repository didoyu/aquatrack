from rest_framework import serializers

from .models import BillingForecast, RateSchedule, RateTier


class RateTierSerializer(serializers.ModelSerializer):
    class Meta:
        model = RateTier
        fields = ("lower_bound", "upper_bound", "rate_per_cubic_meter")


class RateScheduleSerializer(serializers.ModelSerializer):
    tiers = RateTierSerializer(many=True, read_only=True)

    class Meta:
        model = RateSchedule
        fields = ("id", "name", "meter_size", "minimum_volume", "minimum_charge", "effective_from", "tiers")


class RateTierInputSerializer(serializers.Serializer):
    lower_bound = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)
    upper_bound = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True, min_value=0)
    rate_per_cubic_meter = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)

    def validate(self, attrs):
        upper = attrs.get("upper_bound")
        if upper is not None and upper <= attrs["lower_bound"]:
            raise serializers.ValidationError("Tier upper_bound must be greater than lower_bound.")
        return attrs


class RateScheduleUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    minimum_volume = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)
    minimum_charge = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    tiers = RateTierInputSerializer(many=True)

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Schedule name cannot be blank.")
        return value

    def validate_tiers(self, value):
        if not value:
            raise serializers.ValidationError("At least one rate tier is required.")
        ordered = sorted(value, key=lambda item: item["lower_bound"])
        for index, tier in enumerate(ordered[:-1]):
            if tier.get("upper_bound") is None:
                raise serializers.ValidationError("Only the highest tier may have an unlimited upper bound.")
            if ordered[index + 1]["lower_bound"] < tier["upper_bound"]:
                raise serializers.ValidationError("Rate tiers must not overlap.")
        return ordered


class BillingForecastSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillingForecast
        fields = ("id", "household", "forecast_month", "generated_on", "consumed_to_date",
                  "predicted_consumption", "predicted_bill", "average_flow_rate", "method",
                  "actual_consumption", "actual_bill")
