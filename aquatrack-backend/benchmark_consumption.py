"""Local PostgreSQL only. Run with python benchmark_consumption.py. Creates a disposable test DB."""
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timedelta
from threading import Event
from time import perf_counter
from unittest.mock import patch


def benchmark():
    from django.db import connections, connection
    from django.utils import timezone
    from django.test import RequestFactory
    from rest_framework_simplejwt.tokens import AccessToken
    from config.wsgi import pi_application
    from monitoring.test_consumption import fixture, reference_liters
    from monitoring.services import aggregation, dashboard
    from billing import services
    from monitoring import views

    home, sensor = fixture()
    token = str(AccessToken.for_user(home.owner))
    now = timezone.make_aware(datetime(2026, 12, 15, 12))
    start = now.replace(day=1, hour=0)
    with connection.cursor() as c:
        c.execute("""
            INSERT INTO monitoring_waterreading
            (household_id, sensor_id, timestamp, flow_rate, sampling_interval,
             water_volume, edge_flag, is_anomalous, created_at)
            SELECT %s, %s, %s - i * interval '1 minute', 1.5, 60,
                   mod(347238-i, 9000)*1.5, false, false, %s
            FROM generate_series(347238, 1, -1) i
        """, [home.pk, sensor.pk, now, now])
        c.execute("ANALYZE monitoring_waterreading")
    services.get_active_schedule()

    def request(path, started):
        environ = RequestFactory().get(path, HTTP_HOST="localhost",
                                       HTTP_AUTHORIZATION="Bearer " + token).environ
        status = []

        def signal(execute, sql, params, many, context):
            if "monitoring_waterreading" in sql.lower():
                started.set()
            return execute(sql, params, many, context)

        try:
            with connection.execute_wrapper(signal):
                response = pi_application(environ, lambda code, headers: status.append(code))
                try:
                    body = b"".join(response)
                finally:
                    response.close()
            assert status == ["200 OK"], status
            return perf_counter(), json.loads(body)
        finally:
            started.set()
            connections.close_all()

    def measure(pool, endpoint):
        started = Event()
        t = perf_counter()
        api = pool.submit(request, f"/api/households/{home.pk}/{endpoint}/", started)
        if not started.wait(15):
            raise TimeoutError("Reading query did not start")
        sent = perf_counter()
        health = pool.submit(request, "/api/health/", Event())
        finished, payload = api.result()
        responded, _ = health.result()
        print(endpoint, "API %.1f ms, health %.1f ms" % ((finished-t)*1000, (responded-sent)*1000))
        return payload

    expected = {}
    for name, function in [("legacy", reference_liters), ("checkout", aggregation.liters_between)]:
        with ExitStack() as stack:
            stack.enter_context(patch.object(timezone, "now", return_value=now))
            if name == "legacy":
                stack.enter_context(patch.object(dashboard, "liters_since", lambda h, starts, end:
                                                 tuple(function(h, s, end) for s in starts)))
                for module in (services, views):
                    stack.enter_context(patch.object(module, "liters_between", function))
            print(name, flush=True)
            captured = []
            def capture(execute, sql, params, many, context):
                captured.append((sql, params))
                return execute(sql, params, many, context)
            with connection.execute_wrapper(capture):
                total = function(home, start, now)
            assert total == 20880 * 1.5, total
            sql, params = captured[-1]
            with connection.cursor() as c:
                c.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
                for line, in c:
                    if any(word in line for word in ("Execution Time", "Scan", "WindowAgg", "Sort Method", "SubPlan")):
                        print(line)
            with ThreadPoolExecutor(max_workers=1) as pool:
                for endpoint in ("dashboard", "monthly-metrics"):
                    result = measure(pool, endpoint)
                    assert expected.setdefault(endpoint, result) == result, endpoint
            if name == "checkout":
                with ThreadPoolExecutor(max_workers=2) as pool:
                    print("two slots")
                    for endpoint in ("dashboard", "monthly-metrics"):
                        assert measure(pool, endpoint) == expected[endpoint]


if __name__ == "__main__":
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from django.db import connection
    from django.test.runner import DiscoverRunner
    if connection.vendor != "postgresql" or connection.settings_dict["HOST"] not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit("Requires local PostgreSQL")
    db = "test_meter_" + uuid.uuid4().hex
    connection.settings_dict["TEST"]["NAME"] = db
    runner = DiscoverRunner(interactive=True)
    old = runner.setup_databases()
    try:
        if connection.settings_dict["NAME"] != db:
            raise RuntimeError("Expected isolated test database")
        benchmark()
    finally:
        runner.teardown_databases(old)
