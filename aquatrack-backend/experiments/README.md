# AquaTrack ML Experiments

Run the complete reproducible synthetic experiment from the backend environment:

```powershell
Set-Location C:\Users\user\Documents\AT\aquatrack\aquatrack-backend
& .\.venv\Scripts\python.exe .\experiments\run_ml_pipeline.py --days 30 --seed 42 --window-minutes 60 --stride 15
```

The script creates:

- `output/synthetic_household.csv`
- `output/chronological_splits.csv`
- `output/model_metrics.json`
- `output/model_configs.json`
- `output/walk_forward.json`
- `output/billing_results.json`
- `output/alert_tests.json`
- `output/gru_loss.png`
- `output/model_test_metrics.png`
- `output/CHAPTER4_CHAPTER5_PRELIMINARY.md`
- `output/models/*.keras`, `*.joblib`

The household dataset is synthetic and labeled. The public GIS dataset is not used unless an actual local file is found by the script. Hardware, household-deployment, and SUS results are not generated.

## Phase 2: preprocess actual household readings

Preprocess the exported, unlabeled Household 2 CSV without changing the source file,
database, or Phase 1 outputs:

```powershell
& .\.venv\Scripts\python.exe .\experiments\preprocess_actual_data.py
```

The script writes minute aggregates, a training-partition-only feature scaler,
120-feature 60-minute windows, and `output/phase2_actual/preprocessing_report.json`.
It makes a chronological 70/15/15 split before creating windows, separates
collection segments at gaps longer than 60 seconds, and never assigns normal labels
to unlabeled readings. The generated windows are preprocessing artifacts only;
this command does not train a model.

Run the focused preprocessing tests with:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s .\experiments -p "test_preprocess_actual_data.py"
```

## Phase 2: train actual-data anomaly models

After reviewing the Phase 2 preprocessing outputs, train the three anomaly models
without changing the prepared windows or the deployed `output/models` artifacts:

```powershell
& .\.venv\Scripts\python.exe .\experiments\train_phase2_models.py
```

Artifacts are written to `output/phase2_actual/training_results/`. The script uses
the already-scaled NPZ arrays, fits only on training windows, and calibrates each
threshold to the validation score 95th percentile (higher quantile); it freezes
those thresholds before test scoring. The training period is only an assumed-normal
baseline, not confirmed ground truth. Scores and anomaly rates are exploratory and
must not be interpreted as accuracy without independent labels.

Run its focused tests with:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s .\experiments -p "test_phase2_training.py"
```

## Phase 2: synthetic leak-injection evaluation

After reviewing the held-out Phase 2 test partition and trained artifacts, prepare the
prespecified synthetic scenarios and test-only windows first. This phase does not load
or score the models:

```powershell
& .\.venv\Scripts\python.exe .\experiments\evaluate_phase2_synthetic.py prepare
```

Review `output/phase2_actual/synthetic_evaluation/scenario_definitions.json` and
`episode_manifest.csv`, then run the models using the frozen validation thresholds:

```powershell
& .\.venv\Scripts\python.exe .\experiments\evaluate_phase2_synthetic.py evaluate
& .\.venv\Scripts\python.exe -m unittest discover -s .\experiments -p "test_evaluate_phase2_synthetic.py"
```

The evaluator uses only copied Household 2 test-partition minutes, applies the
training-fitted scaler once, and does not retrain models or alter source artifacts.
It writes window labels, timestamped scores, metrics, plots, alert replays, hashes,
and a report to `output/phase2_actual/synthetic_evaluation/`. Synthetic labels and
alert replays are not physical ground truth; overlapping windows and reused
background timestamps are correlated. Flow/pressure injection parameters are
explicit simulation assumptions, and the unlabeled background is only assumed
predominantly normal. These results do not establish household leak-detection
accuracy or independently validate any model.
