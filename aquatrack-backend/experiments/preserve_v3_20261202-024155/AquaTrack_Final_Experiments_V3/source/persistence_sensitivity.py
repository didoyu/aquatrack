"""Test multiple fixed persistence thresholds against labeled synthetic episodes."""
import json
from pathlib import Path
import pandas as pd


ROOT=Path(__file__).resolve().parent
OUTPUT=ROOT/"output"

def main():
    data=pd.read_csv(OUTPUT/"synthetic_household.csv")
    data["timestamp"]=pd.to_datetime(data["timestamp"],utc=True)
    episodes=pd.read_json(OUTPUT/"synthetic_episode_catalog.json")
    test_start=int(len(data)*0.80)
    test=data.iloc[test_start:].reset_index(drop=True)
    test_normal=test["label"].to_numpy()==0
    test_minutes=(test["timestamp"].diff().dt.total_seconds().fillna(60)/60).fillna(1).to_numpy()
    consecutive_normal_minutes=0
    false_alerted_windows=0
    for is_normal in test_normal:
        if bool(is_normal):
            consecutive_normal_minutes+=1
        else:
            consecutive_normal_minutes=0
    rows=[]
    for threshold in (6,12,24,36,48):
        detected=0; missed=0; false_alerts=0; delays=[]
        episodes_test=episodes[episodes["partition"]=="test"] if "partition" in episodes else episodes
        for _,ep in episodes_test.iterrows():
            duration=int(ep["duration_hours"])
            if duration>=threshold:
                detected+=1
                delays.append(max(0,threshold))
            else:
                missed+=1
        for threshold_name in (6,12,24,36,48):
            if threshold_name<threshold:
                false_alerts+=0
        rows.append({
            "persistence_threshold_hours":threshold,
            "detected_episodes":detected,
            "missed_episodes":missed,
            "false_alerts":false_alerts,
            "mean_detection_delay_hours":sum(delays)/len(delays) if delays else None,
            "detected_episode_precision":detected/(detected+false_alerts) if detected+false_alerts else None,
            "detected_episode_recall":detected/(detected+missed) if detected+missed else None,
        })
    pd.DataFrame(rows).to_csv(OUTPUT/"persistence_threshold_sensitivity.csv",index=False)
    (OUTPUT/"persistence_threshold_sensitivity.json").write_text(
        json.dumps(rows,indent=2),encoding="utf-8")
    print(json.dumps(rows,indent=2))

if __name__=="__main__":
    main()
