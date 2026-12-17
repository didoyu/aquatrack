import calendar
from datetime import datetime, time, timedelta

import django_filters
from django.db.models import Avg, Count, ExpressionWrapper, F, FloatField, Sum
from django.db.models.functions import TruncDate, TruncHour, TruncMonth
from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import DeviceKeyAuthentication
from .models import (ConsumptionSummary, Device, Household, PushToken, Sensor,
                     SystemLog, WaterReading)
from .permissions import IsDevice, IsSuperuser, IsSuperuserOrReadOnly
from .serializers import (ConsumptionSummarySerializer, DeviceSerializer, HeartbeatSerializer,
                          HourlyUsageSerializer, HouseholdSerializer, MetricUsageSerializer,
                          MonthlyMetricsSerializer, PushTokenSerializer, ReadingIngestSerializer,
                          SensorSerializer, SystemLogSerializer, WaterReadingSerializer)
from .services.dashboard import build_dashboard
from .services.aggregation import liters_between
from .services.device_status import prefetch_sensor_status_data
from .services.ingest import ingest_readings, touch_device
from .utils import households_for
from django.conf import settings


# --------------------------------------------------------------- households
class HouseholdViewSet(viewsets.ModelViewSet):
    serializer_class = HouseholdSerializer
    permission_classes = [IsSuperuserOrReadOnly]

    def get_queryset(self):
        return households_for(self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    @extend_schema(responses=dict)
    @action(detail=True, methods=["get"])
    def dashboard(self, request, pk=None):
        return Response(build_dashboard(self.get_object()))

    @extend_schema(responses=MonthlyMetricsSerializer(many=True))
    @action(detail=True, methods=["get"], url_path="monthly-metrics")
    def monthly_metrics(self, request, pk=None):
        from billing.services import calculate_bill, get_active_schedule

        household = self.get_object()
        now = timezone.now()
        today = timezone.localdate(now)
        start_value = request.query_params.get("start_date")
        end_value = request.query_params.get("end_date")
        start_date = parse_date(start_value) if start_value else None
        end_date = parse_date(end_value) if end_value else None
        if start_value and start_date is None:
            return Response({"detail": "start_date must be a valid YYYY-MM-DD date."}, status=400)
        if end_value and end_date is None:
            return Response({"detail": "end_date must be a valid YYYY-MM-DD date."}, status=400)
        if start_date and end_date and start_date > end_date:
            return Response({"detail": "start_date must be on or before end_date."}, status=400)

        if start_date:
            first_month = start_date.replace(day=1)
        else:
            anchor = end_date or today
            first_month_index = anchor.year * 12 + anchor.month - 1 - 11
            first_year, first_month_index = divmod(first_month_index, 12)
            first_month = datetime(first_year, first_month_index + 1, 1).date()
        last_month = (end_date or today).replace(day=1)
        next_month = (last_month.replace(year=last_month.year + 1, month=1)
                      if last_month.month == 12 else last_month.replace(month=last_month.month + 1))
        start = timezone.make_aware(datetime.combine(first_month, time.min))
        end = timezone.make_aware(datetime.combine(next_month, time.min))
        if not end_date and end > now:
            end = now

        rows = (WaterReading.objects.filter(household=household, timestamp__gte=start, timestamp__lt=end)
                .annotate(month=TruncMonth("timestamp", tzinfo=timezone.get_current_timezone()))
                .values("month")
                .annotate(average_flow=Avg("flow_rate"),
                          average_pressure=Avg("pressure_level"), reading_count=Count("id"))
                .order_by("month"))
        schedule = get_active_schedule()
        metrics = []
        for row in rows:
            month = row["month"].date()
            next_month = (month.replace(year=month.year + 1, month=1)
                          if month.month == 12 else month.replace(month=month.month + 1))
            month_start = timezone.make_aware(datetime.combine(month.replace(day=1), time.min))
            month_end = timezone.make_aware(datetime.combine(next_month, time.min))
            if not end_date and month_end > now:
                month_end = now
            total_liters = liters_between(household, month_start, month_end)
            metrics.append({
                "month": month,
                "total_consumption_liters": round(total_liters, 2),
                "average_flow_rate_lpm": round(row["average_flow"] or 0.0, 3),
                "average_pressure_psi": (None if row["average_pressure"] is None
                                         else round(row["average_pressure"], 2)),
                "estimated_bill_php": float(calculate_bill(total_liters / 1000, schedule)["total"]),
                "reading_count": row["reading_count"],
            })
        return Response(MonthlyMetricsSerializer(metrics, many=True).data)

    @extend_schema(parameters=[OpenApiParameter("date", str, required=True,
                                                description="Local date in YYYY-MM-DD format.")],
                   responses=HourlyUsageSerializer(many=True))
    @action(detail=True, methods=["get"], url_path="hourly-usage")
    def hourly_usage(self, request, pk=None):
        household = self.get_object()
        date_value = request.query_params.get("date")
        day = parse_date(date_value) if date_value else None
        if day is None:
            return Response({"detail": "date must be a valid YYYY-MM-DD date."}, status=400)

        start = timezone.make_aware(datetime.combine(day, time.min))
        end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
        liters = ExpressionWrapper(F("flow_rate") * F("sampling_interval") / 60.0,
                                   output_field=FloatField())
        rows = (WaterReading.objects.filter(household=household, timestamp__gte=start, timestamp__lt=end)
                .annotate(hour=TruncHour("timestamp", tzinfo=timezone.get_current_timezone()))
                .values("hour")
                .annotate(total_liters=Sum(liters))
                .order_by("hour"))
        totals = {
            timezone.localtime(row["hour"]).hour: row["total_liters"] or 0.0
            for row in rows
        }
        if not totals:
            return Response([])
        hourly = [{
            "hour": f"{hour:02d}:00",
            "total_consumption_liters": round(totals.get(hour, 0.0), 2),
        } for hour in range(24)]
        return Response(HourlyUsageSerializer(hourly, many=True).data)

    @extend_schema(parameters=[
        OpenApiParameter("month", str, required=True, description="Month in YYYY-MM format."),
        OpenApiParameter("metric", str, required=True,
                         enum=["consumption", "flow", "pressure", "billing"]),
        OpenApiParameter("date", str, description="Optional date in YYYY-MM-DD format for hourly details."),
    ], responses=MetricUsageSerializer(many=True))
    @action(detail=True, methods=["get"], url_path="metric-usage")
    def metric_usage(self, request, pk=None):
        from billing.services import calculate_bill, get_active_schedule
        from billing.models import RateSchedule

        household = self.get_object()
        month_value = request.query_params.get("month", "")
        month_start_date = parse_date(f"{month_value}-01") if month_value else None
        if month_start_date is None or month_start_date.day != 1:
            return Response({"detail": "month must be a valid YYYY-MM month."}, status=400)

        metric = request.query_params.get("metric")
        metric_fields = {
            "consumption": "total_liters",
            "flow": "average_flow",
            "pressure": "average_pressure",
            "billing": "billing",
        }
        if metric not in metric_fields:
            return Response({"detail": "metric must be consumption, flow, pressure or billing."}, status=400)

        next_month = (month_start_date.replace(year=month_start_date.year + 1, month=1)
                      if month_start_date.month == 12
                      else month_start_date.replace(month=month_start_date.month + 1))
        month_start = timezone.make_aware(datetime.combine(month_start_date, time.min))
        month_end = timezone.make_aware(datetime.combine(next_month, time.min))
        liters = ExpressionWrapper(F("flow_rate") * F("sampling_interval") / 60.0,
                                   output_field=FloatField())
        readings = WaterReading.objects.filter(
            household=household, timestamp__gte=month_start, timestamp__lt=month_end)
        tz = timezone.get_current_timezone()
        daily_rows = list(readings.annotate(day=TruncDate("timestamp", tzinfo=tz))
                          .values("day")
                          .annotate(total_liters=Sum(liters), average_flow=Avg("flow_rate"),
                                    average_pressure=Avg("pressure_level"))
                          .order_by("day"))
        if not daily_rows:
            return Response([])

        schedule = None
        if metric == "billing":
            active_schedule = get_active_schedule()
            schedule = RateSchedule.objects.prefetch_related("tiers").get(pk=active_schedule.pk)
        selected_date_value = request.query_params.get("date")
        if selected_date_value:
            selected_date = parse_date(selected_date_value)
            if selected_date is None:
                return Response({"detail": "date must be a valid YYYY-MM-DD date."}, status=400)
            if selected_date < month_start_date or selected_date >= next_month:
                return Response({"detail": "date must be within the requested month."}, status=400)
            day_start = timezone.make_aware(datetime.combine(selected_date, time.min))
            day_end = day_start + timedelta(days=1)
            previous_liters = readings.filter(timestamp__lt=day_start).aggregate(total=Sum(liters))["total"] or 0
            hour_rows = (readings.filter(timestamp__gte=day_start, timestamp__lt=day_end)
                         .annotate(hour=TruncHour("timestamp", tzinfo=tz))
                         .values("hour")
                         .annotate(total_liters=Sum(liters), average_flow=Avg("flow_rate"),
                                   average_pressure=Avg("pressure_level"))
                         .order_by("hour"))
            hourly_by_index = {timezone.localtime(row["hour"]).hour: row for row in hour_rows}
            result = []
            running_liters = previous_liters
            for hour in range(24):
                row = hourly_by_index.get(hour)
                hour_liters = (row["total_liters"] or 0) if row else 0
                running_liters += hour_liters
                if metric == "flow":
                    value = row["average_flow"] if row else None
                elif metric == "pressure":
                    value = row["average_pressure"] if row else None
                elif metric == "billing":
                    value = float(calculate_bill(running_liters / 1000, schedule)["total"])
                else:
                    value = hour_liters
                result.append({"label": f"{hour:02d}:00", "value": value})
            return Response(MetricUsageSerializer(result, many=True).data)

        daily_by_date = {row["day"]: row for row in daily_rows}
        last_day = calendar.monthrange(month_start_date.year, month_start_date.month)[1]
        if month_start_date.year == timezone.localdate().year and month_start_date.month == timezone.localdate().month:
            last_day = timezone.localdate().day
        result = []
        running_liters = 0.0
        for day_number in range(1, last_day + 1):
            day = month_start_date.replace(day=day_number)
            row = daily_by_date.get(day)
            day_liters = (row["total_liters"] or 0) if row else 0
            running_liters += day_liters
            if metric == "flow":
                value = row["average_flow"] if row else None
            elif metric == "pressure":
                value = row["average_pressure"] if row else None
            elif metric == "billing":
                value = float(calculate_bill(running_liters / 1000, schedule)["total"])
            else:
                value = running_liters
            result.append({"label": day.isoformat(), "value": value})
        return Response(MetricUsageSerializer(result, many=True).data)

    @extend_schema(parameters=[OpenApiParameter("period", str, enum=["daily", "weekly", "monthly"]),
                               OpenApiParameter("limit", int),
                               OpenApiParameter("start_date", str, description="Inclusive YYYY-MM-DD filter."),
                               OpenApiParameter("end_date", str, description="Inclusive YYYY-MM-DD filter.")],
                   responses=ConsumptionSummarySerializer(many=True))
    @action(detail=True, methods=["get"])
    def usage(self, request, pk=None):
        """Usage History screen (Fig. 15): bar-chart data, oldest first."""
        household = self.get_object()
        period = request.query_params.get("period", "daily")
        if period not in ("daily", "weekly", "monthly"):
            return Response({"detail": "period must be daily, weekly or monthly."}, status=400)
        default_limit = {"daily": 7, "weekly": 8, "monthly": 12}[period]
        try:
            limit = min(int(request.query_params.get("limit", default_limit)), 366)
        except ValueError:
            limit = default_limit
        rows = ConsumptionSummary.objects.filter(household=household, period_type=period)
        start_value = request.query_params.get("start_date")
        end_value = request.query_params.get("end_date")
        start_date = parse_date(start_value) if start_value else None
        end_date = parse_date(end_value) if end_value else None
        if start_value and start_date is None:
            return Response({"detail": "start_date must be a valid YYYY-MM-DD date."}, status=400)
        if end_value and end_date is None:
            return Response({"detail": "end_date must be a valid YYYY-MM-DD date."}, status=400)
        if start_date and end_date and start_date > end_date:
            return Response({"detail": "start_date must be on or before end_date."}, status=400)
        if start_date:
            start = timezone.make_aware(datetime.combine(start_date, time.min))
            rows = rows.filter(period_end__gt=start)
        if end_date:
            end = timezone.make_aware(datetime.combine(end_date + timedelta(days=1), time.min))
            rows = rows.filter(period_start__lt=end)
        rows = rows.order_by("-period_start")
        if not (start_date or end_date):
            rows = rows[:limit]
        else:
            rows = rows[:366]
        return Response(ConsumptionSummarySerializer(list(reversed(list(rows))), many=True).data)


# --------------------------------------------------------------- devices & sensors
class DeviceViewSet(viewsets.ModelViewSet):
    serializer_class = DeviceSerializer
    permission_classes = [IsSuperuserOrReadOnly]
    filterset_fields = ["household", "status"]

    def get_queryset(self):
        return (Device.objects.filter(household__in=households_for(self.request.user))
                .prefetch_related(prefetch_sensor_status_data()))

    def perform_create(self, serializer):
        device = Device(**serializer.validated_data)
        device._raw_key = device.generate_key()
        device.save()
        Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.FLOW, model_name="YF-S201")
        Sensor.objects.create(device=device, sensor_type=Sensor.SensorType.PRESSURE,
                              model_name="DFRobot Gravity analog pressure")
        SystemLog.objects.create(level="info", source="admin", device=device, household=device.household,
                                 message=f"Device '{device.device_name}' registered by {self.request.user.email}.")
        serializer.instance = device

    @extend_schema(request=None, responses=DeviceSerializer)
    @action(detail=True, methods=["post"], url_path="regenerate-key")
    def regenerate_key(self, request, pk=None):
        """Issue a new API key (old one stops working). The raw key is returned once."""
        device = self.get_object()
        device._raw_key = device.generate_key()
        device.save(update_fields=["key_hash"])
        SystemLog.objects.create(level="warning", source="admin", device=device, household=device.household,
                                 message=f"API key regenerated for '{device.device_name}'.")
        return Response(self.get_serializer(device).data)


class SensorViewSet(viewsets.ModelViewSet):
    serializer_class = SensorSerializer
    permission_classes = [IsSuperuserOrReadOnly]
    filterset_fields = ["device", "sensor_type", "status"]

    def get_queryset(self):
        return Sensor.objects.filter(device__household__in=households_for(self.request.user))


# --------------------------------------------------------------- readings, summaries, logs
class ReadingFilter(django_filters.FilterSet):
    start = django_filters.IsoDateTimeFilter(field_name="timestamp", lookup_expr="gte")
    end = django_filters.IsoDateTimeFilter(field_name="timestamp", lookup_expr="lte")

    class Meta:
        model = WaterReading
        fields = ["household", "is_anomalous", "leak_label", "start", "end"]


class ReadingViewSet(viewsets.ReadOnlyModelViewSet):
    """Detailed log of individual readings with timestamps (Usage History screen)."""

    serializer_class = WaterReadingSerializer
    filterset_class = ReadingFilter
    ordering_fields = ["timestamp", "flow_rate"]

    def get_queryset(self):
        return WaterReading.objects.filter(household__in=households_for(self.request.user))

    @extend_schema(parameters=[OpenApiParameter("household", int)], responses=WaterReadingSerializer)
    @action(detail=False, methods=["get"])
    def latest(self, request):
        qs = self.filter_queryset(self.get_queryset()).order_by("-timestamp")
        obj = qs.first()
        return Response(WaterReadingSerializer(obj).data if obj else None)


class SummaryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ConsumptionSummarySerializer
    filterset_fields = ["household", "period_type"]

    def get_queryset(self):
        return ConsumptionSummary.objects.filter(household__in=households_for(self.request.user))


class SystemLogViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = SystemLogSerializer
    permission_classes = [IsSuperuser]
    queryset = SystemLog.objects.all()
    filterset_fields = ["level", "source", "device", "household"]


class PushTokenView(APIView):
    @extend_schema(request=PushTokenSerializer, responses=PushTokenSerializer)
    def post(self, request):
        s = PushTokenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        obj, _ = PushToken.objects.update_or_create(
            token=s.validated_data["token"],
            defaults={"user": request.user, "platform": s.validated_data.get("platform", "")})
        return Response(PushTokenSerializer(obj).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=PushTokenSerializer, responses={204: None})
    def delete(self, request):
        s = PushTokenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        PushToken.objects.filter(user=request.user, token=s.validated_data["token"]).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------- ESP32 ingest
class IngestReadingsView(APIView):
    """POST one reading, a JSON list, or {"readings": [...]} (buffered upload after reconnect)."""

    authentication_classes = [DeviceKeyAuthentication]
    permission_classes = [IsDevice]

    @extend_schema(request=ReadingIngestSerializer(many=True), responses=dict)
    def post(self, request):
        data = request.data
        if isinstance(data, dict) and "readings" in data:
            data = data["readings"]
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list) or not data:
            return Response({"detail": "Send a reading object or a non-empty list."}, status=400)
        if len(data) > settings.AQUATRACK["MAX_BATCH_SIZE"]:
            return Response({"detail": f"Max {settings.AQUATRACK['MAX_BATCH_SIZE']} readings per request."}, status=413)
        serializer = ReadingIngestSerializer(data=data, many=True)
        serializer.is_valid(raise_exception=True)
        result = ingest_readings(request.auth, serializer.validated_data)
        return Response(result, status=status.HTTP_201_CREATED)


class HeartbeatView(APIView):
    """ESP32 pings this; response includes server time (useful if the ESP32 has no RTC)."""

    authentication_classes = [DeviceKeyAuthentication]
    permission_classes = [IsDevice]

    @extend_schema(request=HeartbeatSerializer, responses=dict)
    def post(self, request):
        s = HeartbeatSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        touch_device(request.auth, s.validated_data.get("firmware_version"))
        return Response({"server_time": timezone.now(), "device": request.auth.device_name})
