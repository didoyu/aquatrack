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
