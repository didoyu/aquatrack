"""Run measured Django endpoint and alert integration evidence."""
import json
import os
import sys
import time
from pathlib import Path
from statistics import mean, median

import django

ROOT=Path(__file__).resolve().parent
BACKEND=ROOT.parent
OUTPUT=ROOT/"output"
sys.path.insert(0,str(BACKEND))


def percentile(values,p):
    values=sorted(values)
    if not values:
        return None
    k=(len(values)-1)*p
    lo=int(k); hi=min(lo+1,len(values)-1)
    return values[lo]+(values[hi]-values[lo])*(k-lo)


def summary(values):
    return {"sample_count":len(values),"mean_ms":mean(values) if values else None,
            "median_ms":median(values) if values else None,
            "min_ms":min(values) if values else None,"max_ms":max(values) if values else None,
            "p95_ms":percentile(values,.95),"p99_ms":percentile(values,.99)}


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
    django.setup()
    from django.core.management import call_command
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient
    call_command("migrate",verbosity=0)
    User=get_user_model()
    user,_=User.objects.get_or_create(email="v3-benchmark@aquatrack.local")
    if not user.has_usable_password():
        user.set_password("non-production-benchmark-only")
        user.save()
    client=APIClient(); client.force_authenticate(user)
    endpoints={
        "monitoring_dashboard":"/api/households/",
        "billing_rates":"/api/billing/rates/",
        "billing_calculate":"/api/billing/calculate/?cubic_meters=27",
        "alerts":"/api/alerts/",
        "readings":"/api/readings/",
        "health":"/api/health/",
    }
    measurements={}
    for name,url in endpoints.items():
        timings=[]; statuses=[]
        for _ in range(20):
            start=time.perf_counter_ns()
            response=client.get(url,HTTP_HOST="localhost")
            timings.append((time.perf_counter_ns()-start)/1e6)
            statuses.append(response.status_code)
        measurements[name]={**summary(timings),"statuses":sorted(set(statuses))}

    # Simulated sensor submissions through the actual ingest endpoint.
    from monitoring.models import Household,Device
    household=Household.objects.filter(owner=user).first()
    if household is None:
        household=Household.objects.create(owner=user,name="V3 benchmark household")
    device=Device.objects.filter(household=household).first()
    if device is None:
        device=Device(household=household,device_name="V3-SENSOR")
        device.generate_key(); device.save()
    sensor_key=device.key_hash
    # use device API key only through a test-generated raw key, not persisted here
    raw=device.generate_key(); device.save(update_fields=["key_hash"])
    ingest=APIClient()
    from django.utils import timezone
    now=timezone.now()
    success=0; failed=0; timings=[]; stored_before=household.readings.count()
    from datetime import timedelta
    for i in range(20):
        payload={"timestamp":(now-timedelta(seconds=i*60)).isoformat(),
                 "flow_rate":float(i%5),"pressure_level":38.0,
                 "sampling_interval":60,"edge_flag":False}
        start=time.perf_counter_ns()
        response=ingest.post("/api/ingest/readings/",payload,format="json",
                             HTTP_X_DEVICE_KEY=raw,HTTP_HOST="localhost")
        elapsed=(time.perf_counter_ns()-start)/1e6
        timings.append(elapsed)
        if response.status_code<400: success+=1
        else: failed+=1
    stored_after=household.readings.count()
    report={
        "scope":"actual local desktop Django software; physical network/hardware excluded",
        "endpoint_measurements":measurements,
        "sensor_submission":{
            "attempted":20,"successful":success,"failed":failed,
            "database_storage_success":stored_after-stored_before,
            "end_to_end_processing":summary(timings),
        },
    }
    (OUTPUT/"software_endpoint_benchmarks.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    (OUTPUT/"django_v3_execution.log").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    main()
