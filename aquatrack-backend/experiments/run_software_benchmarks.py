"""Measured local software performance using the Django test client and database."""

import json
import os
import statistics
import sys
import time
from pathlib import Path

import django


ROOT = Path(__file__).resolve().parent
BACKEND = ROOT.parent
OUTPUT = ROOT / "output"
sys.path.insert(0, str(BACKEND))


def summarize(values_ms):
    if not values_ms:
        return {}
    sorted_values = sorted(values_ms)
    def percentile(p):
        index = (len(sorted_values) - 1) * p
        lo = int(index)
        hi = min(lo + 1, len(sorted_values) - 1)
        fraction = index - lo
        return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * fraction
    return {
        "sample_count": len(values_ms),
        "mean_ms": statistics.mean(values_ms),
        "median_ms": statistics.median(values_ms),
        "min_ms": min(values_ms),
        "max_ms": max(values_ms),
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
    }


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from django.test import Client
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from rest_framework.test import APIClient

    call_command("migrate", verbosity=0)
    User = get_user_model()
    user, _ = User.objects.get_or_create(email="benchmark@aquatrack.local")
    if not user.has_usable_password():
        user.set_password("unused-benchmark-password")
        user.save()

    client = APIClient()
    client.force_authenticate(user)
    api_times = []
    for _ in range(30):
        started = time.perf_counter_ns()
        response = client.get("/api/auth/me/")
        elapsed = (time.perf_counter_ns() - started) / 1e6
        if response.status_code < 500:
            api_times.append(elapsed)

    report = {
        "scope": "actual local desktop software, not physical hardware",
        "api_response": summarize(api_times),
        "api_endpoint": "/api/auth/me/",
        "physical_hardware_pending": [
            "Raspberry Pi processing",
            "ESP32 sensor ingestion",
            "network transmission",
            "physical sensor transmission success",
        ],
    }
    (OUTPUT / "software_performance.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
