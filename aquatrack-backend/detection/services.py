"""Leak detection engine implementing business rules 4 and 5."""
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Avg, Count, Max, Min
from django.utils import timezone

from monitoring.models import Household, WaterReading

from .ml_inference import predict_anomaly
from .phase2_inference import infer_phase2_for_reading
from .models import AlertNotification, LeakDetection

# Business rule 5: prioritised physical inspection checklist
INSPECTION_CHECKLIST = [
    {"priority": 1, "item": "Toilet cisterns",
     "how": "Add a few drops of food colouring to the tank. If colour shows in the bowl after 15 minutes without flushing, the flapper is leaking."},
    {"priority": 2, "item": "Visible faucets and under-sink areas",
     "how": "Check every tap, supply hose and P-trap for drips, moisture or corrosion."},
    {"priority": 3, "item": "Outdoor tap connections",
     "how": "Inspect garden taps, hose bibs and outdoor pipe joints for wet soil or pooling water."},
    {"priority": 4, "item": "Meter test",
     "how": "Turn off every fixture and check whether the water meter dial still moves."},
]


def cfg():
    return settings.AQUATRACK


def open_event(household):
    return (LeakDetection.objects.filter(household=household, resolved_at__isnull=True)
            .order_by("-detected_at").first())


def create_alert(household, event, alert_type, severity, message, data=None):
    alert = AlertNotification.objects.create(
        household=household, leak_detection=event, alert_type=alert_type,
        severity=severity, message=message, data=data or {})
    transaction.on_commit(lambda: deliver_alert_notifications(alert.pk))
    return alert


def deliver_alert_notifications(alert_id):
    from .notifications import deliver_alert_notifications as deliver

    deliver(alert_id)


def classify_event(event):
    """Heuristic probable-leak category from the pressure-flow signature (rule 5).
    Active breach: high sustained flow and/or a marked pressure drop. Passive leak: low steady flow."""
    window = WaterReading.objects.filter(
        household=event.household, timestamp__gte=event.detected_at, timestamp__lte=event.last_abnormal_at)
    agg = window.aggregate(avg_flow=Avg("flow_rate"), peak=Max("flow_rate"), avg_p=Avg("pressure_level"))
    baseline = (WaterReading.objects
                .filter(household=event.household, is_anomalous=False,
                        timestamp__gte=event.detected_at - timedelta(days=7), timestamp__lt=event.detected_at,
                        pressure_level__isnull=False, flow_rate__gt=0)
                .aggregate(p=Avg("pressure_level"))["p"])
    event.avg_flow_rate, event.peak_flow_rate = agg["avg_flow"], agg["peak"]
    event.avg_pressure, event.baseline_pressure = agg["avg_p"], baseline

    pressure_drop = 0.0
    if baseline and agg["avg_p"] is not None and baseline > 0:
        pressure_drop = (baseline - agg["avg_p"]) / baseline
    if (agg["avg_flow"] or 0) >= cfg()["ACTIVE_BREACH_FLOW"] or pressure_drop >= cfg()["ACTIVE_BREACH_PRESSURE_DROP"]:
        event.category = LeakDetection.Category.ACTIVE_BREACH
    else:
        event.category = LeakDetection.Category.PASSIVE_LEAK


def alert_payload(event):
    return {
        "detected_at": event.detected_at.isoformat(),
        "duration_hours": event.duration_hours,
        "flow_rate": event.avg_flow_rate,
        "peak_flow_rate": event.peak_flow_rate,
        "pressure": event.avg_pressure,
        "category": event.category,
        "checklist": INSPECTION_CHECKLIST,
    }


def evaluate_stage(event):
    """Escalate stage 0 -> 1 (24 h) -> 2 (48 h) and raise the matching alert (rule 4)."""
    hours = event.duration_hours
    event.anomaly_score = min(1.0, hours / cfg()["STAGE2_HOURS"]) if event.detection_source != "ml" else event.anomaly_score
    new_stage = 2 if hours >= cfg()["STAGE2_HOURS"] else 1 if hours >= cfg()["STAGE1_HOURS"] else 0
    if new_stage > event.stage:
        event.stage = new_stage
        if event.status in (LeakDetection.Status.MONITORING, LeakDetection.Status.INSPECTED):
            event.status = LeakDetection.Status.ACTIVE
        classify_event(event)
        event.save()
        if new_stage == 1:
            create_alert(
                event.household, event, AlertNotification.AlertType.STAGE1, AlertNotification.Severity.WARNING,
                f"Possible leak: abnormal water consumption has continued for {hours:.0f} hours. "
                "Please inspect your plumbing using the checklist.", alert_payload(event))
        else:
            create_alert(
                event.household, event, AlertNotification.AlertType.STAGE2, AlertNotification.Severity.CRITICAL,
                f"Critical: abnormal water consumption has continued for {hours:.0f} hours. "
                "Contact a professional plumber immediately.", alert_payload(event))
    else:
        event.save()


def close_event(event, at, auto=True):
    event.resolved_at = at
    if event.status not in (LeakDetection.Status.FALSE_ALARM,):
        event.status = LeakDetection.Status.RESOLVED
    event.save()
    if event.stage >= 1 and auto:
        create_alert(event.household, event, AlertNotification.AlertType.RESOLVED,
                     AlertNotification.Severity.INFO,
                     f"The abnormal consumption episode ended after {event.duration_hours:.0f} hours.",
                     {"duration_hours": event.duration_hours})


def _pressure_mismatch_in_cooldown(household, kind, now, cooldown_minutes):
    recent = (AlertNotification.objects
              .filter(household=household, alert_type=AlertNotification.AlertType.PRESSURE_MISMATCH)
              .order_by("-sent_at")[:10])
    cutoff = timedelta(minutes=cooldown_minutes)
    for alert in recent:
        if not isinstance(alert.data, dict) or alert.data.get("kind") != kind:
            continue
        window_end = alert.data.get("window_end")
        if isinstance(window_end, str):
            try:
                previous_end = datetime.fromisoformat(window_end)
                if abs((now - previous_end).total_seconds()) < cutoff.total_seconds():
                    return True
                continue
            except ValueError:
                pass
        if (timezone.now() - alert.sent_at) < cutoff:
            return True
    return False


def _baseline_pressure(household, start, end, min_baseline, min_readings, extra_filter=None):
    base_qs = WaterReading.objects.filter(
        household=household,
        timestamp__gte=start,
        timestamp__lt=end,
        is_anomalous=False,
        pressure_level__gte=min_baseline,
    )
    if extra_filter:
        preferred = base_qs.filter(**extra_filter).aggregate(avg_p=Avg("pressure_level"), count=Count("id"))
        if preferred["count"] >= min_readings and preferred["avg_p"] and preferred["avg_p"] >= min_baseline:
            return preferred["avg_p"], preferred["count"]
    fallback = base_qs.aggregate(avg_p=Avg("pressure_level"), count=Count("id"))
    if fallback["count"] >= min_readings and fallback["avg_p"] and fallback["avg_p"] >= min_baseline:
        return fallback["avg_p"], fallback["count"]
    return None, 0


def check_pressure_flow_consistency(household, now):
    """Rule-based pressure-flow mismatch detector complementing ML leak detection.

    Raises a WARNING AlertNotification (with cooldown) when sustained readings show:
      1. No water flow (~0 L/min) while pipe pressure drops >=25% below household baseline.
      2. Active water flow (>=1 L/min) while pipe pressure rises >=25% above household baseline.
    """
    c = cfg()
    if not c.get("PRESSURE_MISMATCH_ENABLED", True):
        return None

    window_minutes = c.get("PRESSURE_MISMATCH_WINDOW_MINUTES", 10)
    min_readings = c.get("PRESSURE_MISMATCH_MIN_READINGS", 3)
    min_baseline = c.get("PRESSURE_MISMATCH_MIN_BASELINE", 1.0)
    zero_flow = c.get("ZERO_FLOW_THRESHOLD", 0.05)
    min_flow = c.get("PRESSURE_MISMATCH_MIN_FLOW", 1.0)
    cooldown_minutes = c.get("PRESSURE_MISMATCH_COOLDOWN_MINUTES", 60)

    recent_start = now - timedelta(minutes=window_minutes)
    baseline_start = recent_start - timedelta(days=7)

    recent = WaterReading.objects.filter(
        household=household,
        timestamp__gte=recent_start,
        timestamp__lte=now,
        pressure_level__isnull=False,
    ).aggregate(
        count=Count("id"),
        avg_p=Avg("pressure_level"),
        avg_flow=Avg("flow_rate"),
        max_flow=Max("flow_rate"),
        min_ts=Min("timestamp"),
        max_ts=Max("timestamp"),
    )

    if recent["count"] < min_readings or recent["avg_p"] is None or recent["min_ts"] is None:
        return None

    min_span = timedelta(seconds=max((window_minutes - 1) * 60, 60))
    if (recent["max_ts"] - recent["min_ts"]) < min_span:
        return None

    recent_p = float(recent["avg_p"])
    avg_flow = float(recent["avg_flow"] or 0.0)
    max_flow = float(recent["max_flow"] or 0.0)

    # Case 1: No water flow, yet pressure dropped significantly below normal static baseline.
    if max_flow <= zero_flow:
        baseline_p, _ = _baseline_pressure(
            household, baseline_start, recent_start, min_baseline, min_readings,
            extra_filter={"flow_rate__lte": zero_flow},
        )
        if baseline_p is not None:
            drop_ratio = (baseline_p - recent_p) / baseline_p
            if drop_ratio >= c.get("PRESSURE_LOW_DROP_RATIO", 0.25):
                kind = "no_flow_low_pressure"
                if _pressure_mismatch_in_cooldown(household, kind, now, cooldown_minutes):
                    return None
                drop_pct = round(drop_ratio * 100, 1)
                return create_alert(
                    household,
                    open_event(household),
                    AlertNotification.AlertType.PRESSURE_MISMATCH,
                    AlertNotification.Severity.WARNING,
                    f"Pressure-flow mismatch: no water flow was detected for {window_minutes} minutes, "
                    f"but pipe pressure dropped {drop_pct:.0f}% below normal "
                    f"({recent_p:.1f} vs {baseline_p:.1f} PSI). Check for a supply outage, upstream leak, "
                    "or stuck flow sensor.",
                    {
                        "kind": kind,
                        "recent_pressure": round(recent_p, 2),
                        "baseline_pressure": round(baseline_p, 2),
                        "drop_percent": drop_pct,
                        "avg_flow_rate": round(avg_flow, 3),
                        "window_minutes": window_minutes,
                        "window_end": now.isoformat(),
                    },
                )

    # Case 2: Active water flow, yet pressure spiked significantly above normal baseline.
    if avg_flow >= min_flow:
        baseline_p, _ = _baseline_pressure(
            household, baseline_start, recent_start, min_baseline, min_readings,
            extra_filter={"flow_rate__gte": min_flow},
        )
        if baseline_p is not None:
            rise_ratio = (recent_p - baseline_p) / baseline_p
            if rise_ratio >= c.get("PRESSURE_HIGH_RISE_RATIO", 0.25):
                kind = "high_pressure_with_flow"
                if _pressure_mismatch_in_cooldown(household, kind, now, cooldown_minutes):
                    return None
                rise_pct = round(rise_ratio * 100, 1)
                return create_alert(
                    household,
                    open_event(household),
                    AlertNotification.AlertType.PRESSURE_MISMATCH,
                    AlertNotification.Severity.WARNING,
                    f"Pressure-flow mismatch: water is flowing ({avg_flow:.1f} L/min) while pipe pressure "
                    f"is {rise_pct:.0f}% above normal ({recent_p:.1f} vs {baseline_p:.1f} PSI). "
                    "Check for a pressure surge, regulator issue, or flow/pressure sensor fault.",
                    {
                        "kind": kind,
                        "recent_pressure": round(recent_p, 2),
                        "baseline_pressure": round(baseline_p, 2),
                        "rise_percent": rise_pct,
                        "avg_flow_rate": round(avg_flow, 3),
                        "window_minutes": window_minutes,
                        "window_end": now.isoformat(),
                    },
                )

    return None


@transaction.atomic
def process_readings(household_id, readings):
    """Run the detector over newly stored readings (any order; sorted here).

    Sets reading.is_anomalous, opens/updates/closes LeakDetection events, and raises alerts.
    Anomaly sources, in priority order: ESP32 edge flag, trained ML model, continuous-flow rule.
    """
    if not readings:
        return
    household = Household.objects.select_for_update().get(pk=household_id)
    c = cfg()
    grace = timedelta(minutes=c["ANOMALY_GRACE_MINUTES"])
    run_start = household.flow_run_started_at
    event = open_event(household)
    changed = []
    phase2_profile = c.get("ML_PROFILE") == "phase2_actual"
    phase2_active = phase2_profile and c.get("ML_MODE") == "active"

    for r in sorted(readings, key=lambda x: x.timestamp):
        if r.flow_rate <= c["ZERO_FLOW_THRESHOLD"]:
            run_start = None
        elif run_start is None:
            run_start = r.timestamp
        rule_flag = run_start is not None and (r.timestamp - run_start) >= timedelta(minutes=c["CONTINUOUS_FLOW_MINUTES"])

        phase2_prediction = None
        ml = None
        if c["EXPERIMENTAL_ML_ENABLED"]:
            if phase2_profile:
                phase2_prediction = infer_phase2_for_reading(r)
            elif r.timestamp.minute % c["ML_STRIDE_MINUTES"] == 0:
                ml = predict_anomaly(r)

        phase2_scored = (
            phase2_prediction is not None
            and phase2_prediction.status == phase2_prediction.Status.SCORED
        )
        phase2_flag = (
            phase2_scored
            and phase2_active
            and phase2_prediction.is_anomalous is True
        )
        ml_flag = bool(phase2_flag or (ml and ml[0]))
        hybrid_rule_fallback = c.get("HYBRID_RULE_FALLBACK_ENABLED", False)
        source = ("edge" if r.edge_flag else
                  "ml" if ml_flag else
                  "rule" if hybrid_rule_fallback and rule_flag else None)
        flagged = source is not None
        event_timestamp = (
            phase2_prediction.window_end
            if phase2_flag or (
                phase2_active
                and phase2_scored
                and event is not None
                and event.detection_source == LeakDetection.Source.ML
            )
            else r.timestamp
        )
        if phase2_flag:
            threshold = max(phase2_prediction.threshold, 1e-9)
            model_score = min(
                1.0,
                max(0.0, (phase2_prediction.anomaly_score - threshold) / threshold * 0.5 + 0.5),
            )
        else:
            model_score = ml[1] if ml_flag else 0.0

        if (
            flagged
            and event is not None
            and phase2_active
            and event.detection_source == LeakDetection.Source.ML
            and event_timestamp - event.last_abnormal_at > grace
        ):
            close_event(event, event_timestamp)
            event = None

        if flagged != r.is_anomalous:
            r.is_anomalous = flagged
            changed.append(r)

        if flagged:
            if event is None:
                started = run_start if (source == "rule" and run_start) else event_timestamp
                event = LeakDetection.objects.create(
                    household=household, first_reading=r, detected_at=started,
                    last_abnormal_at=event_timestamp, detection_source=source,
                    anomaly_score=model_score)
                if source == "edge":
                    create_alert(household, event, AlertNotification.AlertType.EARLY_WARNING,
                                 AlertNotification.Severity.INFO,
                                 "Early warning: the sensor unit noticed unusual water flow. "
                                 "We are monitoring it and will alert you if it persists.",
                                 {"flow_rate": r.flow_rate, "pressure": r.pressure_level})
            elif event_timestamp > event.last_abnormal_at:
                event.last_abnormal_at = event_timestamp
        elif (
            event is not None
            and event_timestamp - event.last_abnormal_at > grace
            and (
                not phase2_active
                or event.detection_source != LeakDetection.Source.ML
                or phase2_scored
            )
        ):
            close_event(event, event_timestamp)
            event = None

    if bulk := [r for r in changed if r.pk]:
        WaterReading.objects.bulk_update(bulk, ["is_anomalous"])
    household.flow_run_started_at = run_start
    household.save(update_fields=["flow_run_started_at"])
    if event is not None:
        evaluate_stage(event)
    latest_ts = max(r.timestamp for r in readings)
    check_pressure_flow_consistency(household, latest_ts)
