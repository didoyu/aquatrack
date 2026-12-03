"""Replay saved One-Class SVM predictions through varying persistence thresholds."""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd


ROOT=Path(__file__).resolve().parent
OUTPUT=ROOT/"output"


def load():
    models=OUTPUT/"models"
    scaler=joblib.load(models/"standard_scaler.joblib")
    metadata=joblib.load(models/"model_metadata.joblib")
    model=joblib.load(models/"one_class_svm.joblib")
    return scaler,model,float(metadata["One-Class SVM"]["threshold"])


def main():
    data=pd.read_csv(OUTPUT/"synthetic_household.csv")
    test=data.iloc[int(len(data)*0.80):].reset_index(drop=True).copy()
    scaler,model,threshold=load()
    values=test[["flow_rate","pressure_level"]].to_numpy(np.float32)
    values=scaler.transform(values)

    prediction=[]
    for end in range(59,len(test),15):
        start=end-59
        window=values[start:end+1].reshape(1,-1)
        score=float(-model.decision_function(window)[0])
        prediction.append(score>=threshold)
    minute_to_prediction={}
    next_prediction=iter(prediction)
    current=False
    for minute in range(len(test)):
        if minute >= 59 and (minute-59)%15==0:
            try:
                current=bool(next(next_prediction))
            except StopIteration:
                pass
        minute_to_prediction[minute]=current

    episodes=[]
    episode_catalog=pd.read_json(OUTPUT/"synthetic_episode_catalog.json")
    test_start=int(len(data)*0.80)
    for _,ep in episode_catalog.iterrows():
        if ep["partition"]=="test":
            episodes.append({
                "name":ep["name"],"kind":"abnormal",
                "start":int(ep["start_index"])-test_start,
                "end":int(ep["end_index"])-test_start,
            })
    episodes.append({"name":"normal-majority","kind":"normal","start":0,"end":len(test)})

    rows=[]
    for threshold_hours in (6,12,24,36,48):
        abnormal_windows=[]
        for end,predicted in minute_to_prediction.items():
            if predicted:
                abnormal_windows.append(end)
        abnormal_streak=0
        alert_minutes=[]
        for minute in range(len(test)):
            predicted=minute_to_prediction.get(minute)
            if predicted is True:
                abnormal_streak+=1
            else:
                abnormal_streak=0
            if abnormal_streak >= threshold_hours*60:
                alert_minutes.append(minute)
                abnormal_streak=0

        detected=0; missed=0; delays=[]
        episode_results=[]
        for episode in episodes:
            if episode["kind"]=="normal":
                continue
            first_alert=next((m for m in alert_minutes
                              if episode["start"] <= m <= episode["end"]),None)
            if first_alert is None:
                missed+=1
                episode_results.append({"episode":episode["name"],
                                        "outcome":"missed","detection_delay_minutes":None})
            else:
                detected+=1
                delay=max(0,first_alert-episode["start"])
                delays.append(delay)
                episode_results.append({"episode":episode["name"],
                                        "outcome":"detected","detection_delay_minutes":delay})

        normal_alerts=0
        normal_alert_minutes=[]
        for minute in alert_minutes:
            if 0 <= minute < len(test) and test.iloc[minute]["label"]==0:
                normal_alerts+=1
                normal_alert_minutes.append(minute)
        rows.append({
            "persistence_threshold_hours":threshold_hours,
            "detected_episodes":detected,
            "missed_episodes":missed,
            "false_alerts":normal_alerts,
            "mean_detection_delay_minutes":float(np.mean(delays)) if delays else None,
            "episode_precision":detected/(detected+normal_alerts) if detected+normal_alerts else None,
            "episode_recall":detected/(detected+missed) if detected+missed else None,
            "normal_alert_minutes":[int(m) for m in normal_alert_minutes],
            "episode_results":episode_results,
        })
    (OUTPUT/"persistence_threshold_sensitivity.json").write_text(
        json.dumps(rows,indent=2),encoding="utf-8")
    pd.DataFrame([{k:v for k,v in r.items() if k!="episode_results"} for r in rows]).to_csv(
        OUTPUT/"persistence_threshold_sensitivity.csv",index=False)
    print(json.dumps(rows,indent=2))

if __name__=="__main__":
    main()
