"""End-to-end ML replay using the saved One-Class SVM and Django alert service."""
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import django
import joblib
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
BACKEND=ROOT.parent
OUTPUT=ROOT/"output"
sys.path.insert(0,str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
django.setup()

from django.contrib.auth import get_user_model
from django.utils import timezone
from detection.models import AlertNotification, LeakDetection
from detection.services import process_readings
from monitoring.models import Device, Household, Sensor, WaterReading


def load_model():
    models=OUTPUT/"models"
    scaler=joblib.load(models/"standard_scaler.joblib")
    metadata=joblib.load(models/"model_metadata.joblib")
    model=joblib.load(models/"one_class_svm.joblib")
    threshold=float(metadata["One-Class SVM"]["threshold"])
    return model,scaler,threshold


def window_prediction(model,scaler,threshold,readings):
    if len(readings)<60:
        return None
    features=np.asarray([[r.flow_rate,r.pressure_level] for r in readings[-60:]],dtype=np.float32)
    scaled=scaler.transform(features).reshape(1,-1)
    score=float(-model.decision_function(scaled)[0])
    return {"abnormal":bool(score>=threshold),"score":score,"threshold":threshold}


def run_scenario(name,flows,pressures,start,missing=None,duplicates=False,out_of_order=False):
    User=get_user_model()
    email=f"ml-replay-{name}@test.local"
    user=User.objects.filter(email=email).first()
    if user is None:
        user=User.objects.create_user(email=email,password="unused-test-password")
    household=Household.objects.create(owner=user,name=name)
    device=Device(household=household,device_name=f"{name}-device")
    device.generate_key(); device.save()
    sensor=Sensor.objects.create(device=device,sensor_type="flow",model_name="YF-S201")
    model,scaler,threshold=load_model()
    readings=[]
    model_predictions=[]
    alert_rows=[]
    anomalies=[]
    for minute,(flow,pressure) in enumerate(zip(flows,pressures)):
        if missing and minute in missing:
            continue
        timestamp=start+timedelta(minutes=minute)
        r=WaterReading.objects.create(sensor=sensor,household=household,timestamp=timestamp,
                                      flow_rate=flow,water_volume=minute*flow/1000.0,
                                      pressure_level=pressure,sampling_interval=60,
                                      edge_flag=False,leak_label=None)
        readings.append(r)
        if minute%15==14 and len(readings)>=60:
            pred=window_prediction(model,scaler,threshold,readings)
            model_predictions.append({"minute":minute,"timestamp":timestamp.isoformat(),**pred})
            r.is_anomalous=pred["abnormal"]
            r.save(update_fields=["is_anomalous"])
            anomalies.append(pred["abnormal"])
    ordered=readings if not out_of_order else list(reversed(readings))
    for r in ordered:
        process_readings(household.pk,[r])
    for alert in AlertNotification.objects.filter(household=household).order_by("sent_at"):
        alert_rows.append({"alert_type":alert.alert_type,"severity":alert.severity,
                           "timestamp":alert.sent_at.isoformat(),
                           "detection_source":alert.leak_detection.detection_source if alert.leak_detection else None})
    leaks=list(LeakDetection.objects.filter(household=household).values(
        "detected_at","stage","detection_source","resolved_at"))
    stage1=next((a for a in alert_rows if a["alert_type"]=="stage1"),None)
    stage2=next((a for a in alert_rows if a["alert_type"]=="stage2"),None)
    return {
        "scenario":name,"model":"One-Class SVM","edge_flags":"disabled","rule_fallback":"disabled",
        "model_predictions":model_predictions,
        "alerts":alert_rows,"leak_events":[
            {"detected_at":x["detected_at"].isoformat(),"stage":x["stage"],
             "detection_source":x["detection_source"],
             "resolved_at":x["resolved_at"].isoformat() if x["resolved_at"] else None}
            for x in leaks],
        "stage1":stage1,"stage2":stage2,
        "expected":{"stage1":None,"stage2":None},
        "observed":{"stage1":bool(stage1),"stage2":bool(stage2)},
        "pass":None,
    }


def main():
    start=timezone.now()-timedelta(days=4)
    scenarios=[]
    scenarios.append(run_scenario("normal", [0.5]*2880,[38]*2880,start))
    scenarios.append(run_scenario("legitimate-high-2h",[8.0]*120+[0.5]*2760,[38]*2880,start))
    scenarios.append(run_scenario("legitimate-high-6h",[8.0]*360+[0.5]*2520,[38]*2880,start))
    scenarios.append(run_scenario("small-leak",[0.5]*300+[0.9]*2580,[38]*300+[37.5]*2580,start))
    scenarios.append(run_scenario("moderate-leak",[0.5]*300+[3.0]*2580,[38]*300+[35.7]*2580,start))
    scenarios.append(run_scenario("sustained-48h",[0.5]*300+[8.0]*2580,[38]*300+[31.0]*2580,start,
                                  missing={360,361},out_of_order=True))
    expected={
        "normal":(False,False),"legitimate-high-2h":(False,False),
        "legitimate-high-6h":(False,False),"small-leak":(False,False),
        "moderate-leak":(False,False),"sustained-48h":(True,True),
    }
    for scenario in scenarios:
        exp1,exp2=expected[scenario["scenario"]]
        obs1=bool(scenario["stage1"])
        obs2=bool(scenario["stage2"])
        scenario["expected"]={"stage1":exp1,"stage2":exp2}
        scenario["observed"]={"stage1":obs1,"stage2":obs2}
        scenario["pass"]=exp1==obs1 and exp2==obs2
    OUTPUT.mkdir(parents=True,exist_ok=True)
    (OUTPUT/"ml_alert_replay.json").write_text(json.dumps(scenarios,indent=2),encoding="utf-8")
    print(json.dumps(scenarios,indent=2))

if __name__=="__main__":
    main()
