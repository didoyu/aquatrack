"""Shadow-first inference using configurable Household 2 Phase 2 models."""
from __future__ import annotations

import json
import logging
import math
from datetime import timedelta, timezone as datetime_timezone
from pathlib import Path

import joblib
import numpy as np
from django.conf import settings
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM

from monitoring.models import WaterReading
from monitoring.services.phase2_features import FEATURES, prepare_live_window

from .models import Phase2Prediction


logger = logging.getLogger(__name__)
ARTIFACT_DIR = (
    Path(__file__).resolve().parent.parent
    / "experiments" / "output" / "phase2_actual" / "training_results"
)
PREPROCESSING_DIR = ARTIFACT_DIR.parent
MODEL_VERSION_BY_NAME = {
    "Dense Autoencoder": "phase2_actual_dense_autoencoder",
    "Isolation Forest": "phase2_actual_isolation_forest",
    "One-Class SVM": "phase2_actual_one_class_svm",
}
MODEL_VERSION = MODEL_VERSION_BY_NAME["Isolation Forest"]
WINDOW_MINUTES = 60
STRIDE_MINUTES = 15
EXPECTED_THRESHOLDS = {
    "Dense Autoencoder": 1.5328689813613892,
    "Isolation Forest": 0.4865933669085365,
    "One-Class SVM": 0.4518018394928831,
}
EXPECTED_FEATURE_NAMES = [
    f"minute_{minute_index:02d}_{feature}"
    for minute_index in range(60)
    for feature in FEATURES
]

_loaded = False
_load_error = None
_model = None
_scaler = None
_threshold = None
_feature_names = None
_model_name = None
_loaded_version = None
_missing_household_id_logged = False


def _configured_model_name() -> str:
    return settings.AQUATRACK.get("ML_PHASE2_MODEL", "Isolation Forest")


def load_phase2_model_artifacts(
    force_reload: bool = False,
    model_name: str | None = None,
) -> dict:
    global _loaded, _load_error, _model, _scaler, _threshold, _feature_names
    global _model_name, _loaded_version
    selected = model_name or _configured_model_name()
    if _loaded and not force_reload and _model_name == selected:
        return {
            "loaded": _model is not None,
            "model": _model_name,
            "model_version": _loaded_version,
            "threshold": _threshold,
            "error": _load_error,
        }

    _loaded = True
    _model = _scaler = _threshold = _feature_names = _loaded_version = None
    _model_name = selected
    _load_error = None
    try:
        if selected not in MODEL_VERSION_BY_NAME:
            raise ValueError(f"Unsupported Phase 2 model '{selected}'")
        model_configurations = json.loads(
            (ARTIFACT_DIR / "model_configurations.json").read_text(encoding="utf-8")
        )
        saved_model_config = model_configurations["models"][selected]
        artifact_names = {
            "Dense Autoencoder": "dense_autoencoder.keras",
            "Isolation Forest": "isolation_forest.joblib",
            "One-Class SVM": "one_class_svm.joblib",
        }
        if selected == "Dense Autoencoder":
            from tensorflow import keras

            model = keras.models.load_model(
                ARTIFACT_DIR / artifact_names[selected], compile=False
            )
        else:
            model = joblib.load(ARTIFACT_DIR / artifact_names[selected])
        scaler = joblib.load(PREPROCESSING_DIR / "feature_scaler.joblib")
        feature_names = json.loads(
            (PREPROCESSING_DIR / "window_feature_names.json").read_text(encoding="utf-8")
        )
        threshold_data = json.loads(
            (ARTIFACT_DIR / "anomaly_thresholds.json").read_text(encoding="utf-8")
        )
        threshold_info = threshold_data["thresholds"][selected]
        threshold = float(threshold_info["threshold"])

        if selected == "Isolation Forest" and not isinstance(model, IsolationForest):
            raise ValueError("Phase 2 artifact is not an Isolation Forest")
        if selected == "One-Class SVM" and not isinstance(model, OneClassSVM):
            raise ValueError("Phase 2 artifact is not a One-Class SVM")
        if selected == "Dense Autoencoder" and model.input_shape[-1] != 120:
            raise ValueError("Phase 2 Autoencoder must accept exactly 120 features")
        if selected != "Dense Autoencoder" and getattr(model, "n_features_in_", None) != 120:
            raise ValueError(f"Phase 2 {selected} must accept exactly 120 features")
        if not isinstance(scaler, StandardScaler):
            raise ValueError("Phase 2 preprocessing artifact is not a StandardScaler")
        if getattr(scaler, "n_features_in_", None) != len(FEATURES):
            raise ValueError("Phase 2 feature scaler must accept exactly flow and pressure")
        if feature_names != EXPECTED_FEATURE_NAMES:
            raise ValueError("Phase 2 feature names/order do not match the live feature layout")
        if (
            threshold_info.get("calibration_partition") != "validation"
            or threshold_info.get("calibration_percentile") != 95
            or threshold_info.get("quantile_method") != "higher"
            or threshold_data.get("test_partition_used_for_calibration") is not False
        ):
            raise ValueError("Phase 2 threshold provenance does not match the reviewed policy")
        if not math.isclose(
            threshold, EXPECTED_THRESHOLDS[selected], rel_tol=0.0, abs_tol=1e-12
        ):
            raise ValueError(f"Saved {selected} threshold differs from the trained threshold")
        if selected == "Isolation Forest" and (
            getattr(model, "n_estimators", None) != saved_model_config["n_estimators"]
            or getattr(model, "contamination", None) != saved_model_config["contamination"]
            or getattr(model, "random_state", None) != saved_model_config["random_state"]
        ):
            raise ValueError("Phase 2 Isolation Forest configuration differs from training")
        if selected == "One-Class SVM" and (
            getattr(model, "kernel", None) != saved_model_config["kernel"]
            or not math.isclose(
                float(getattr(model, "nu", -1)), saved_model_config["nu"], abs_tol=1e-12
            )
            or getattr(model, "gamma", None) != saved_model_config["gamma"]
        ):
            raise ValueError("Phase 2 One-Class SVM configuration differs from training")
        if selected == "Dense Autoencoder" and list(saved_model_config["architecture"]) != [
            120, 64, 16, 64, 120
        ]:
            raise ValueError("Phase 2 Autoencoder configuration differs from training")

        _model, _scaler, _threshold, _feature_names = model, scaler, threshold, feature_names
        _model_name = selected
        _loaded_version = MODEL_VERSION_BY_NAME[selected]
    except Exception as exc:
        _model = _scaler = _threshold = _feature_names = _loaded_version = None
        _load_error = f"{type(exc).__name__}: {exc}"
        logger.exception("Could not load Phase 2 %s deployment artifacts", selected)
    return {
        "loaded": _model is not None,
        "model": selected,
        "model_version": _loaded_version,
        "threshold": _threshold,
        "error": _load_error,
    }


def completed_window_end(reading_timestamp, stride_minutes: int = 15):
    if reading_timestamp.tzinfo is None:
        raise ValueError("Reading timestamps must be timezone-aware")
    if stride_minutes <= 0:
        raise ValueError("Inference stride must be positive")
    current_minute = reading_timestamp.astimezone(datetime_timezone.utc).replace(
        second=0, microsecond=0
    )
    if current_minute.minute % stride_minutes:
        return None
    return current_minute - timedelta(minutes=1)


def score_phase2_window(features) -> tuple[float, bool]:
    if _model is None or _threshold is None or _model_name is None:
        raise RuntimeError("Phase 2 model artifacts have not been loaded")
    values = np.asarray(features, dtype=np.float32)
    if values.shape != (1, 120) or not np.isfinite(values).all():
        raise ValueError("Phase 2 scoring requires one finite 120-feature window")
    if _model_name == "Dense Autoencoder":
        reconstructed = _model(values, training=False).numpy()
        score = float(np.mean(np.square(values - reconstructed)))
    elif _model_name == "Isolation Forest":
        score = float(-_model.score_samples(values)[0])
    else:
        score = float(-_model.decision_function(values)[0])
    if not math.isfinite(score):
        raise ValueError(f"Phase 2 {_model_name} produced a non-finite anomaly score")
    return score, score >= _threshold


def infer_phase2_for_reading(reading):
    """Persist at most one scored/insufficient attempt for a completed window."""
    global _missing_household_id_logged
    config = settings.AQUATRACK
    if (
        not config.get("EXPERIMENTAL_ML_ENABLED", False)
        or config.get("ML_PROFILE") != "phase2_actual"
    ):
        return None

    model_name = config.get("ML_PHASE2_MODEL", "Isolation Forest")
    if model_name not in MODEL_VERSION_BY_NAME:
        logger.error("Unsupported Phase 2 model selection: %s", model_name)
        return None
    model_version = MODEL_VERSION_BY_NAME[model_name]
    household_id = config.get("ML_HOUSEHOLD_ID")
    if household_id is None:
        if not _missing_household_id_logged:
            logger.error(
                "Phase 2 inference is selected but AQUATRACK_ML_HOUSEHOLD_ID is not configured"
            )
            _missing_household_id_logged = True
        return None
    if reading.household_id != household_id:
        return None

    window_end = completed_window_end(
        reading.timestamp, STRIDE_MINUTES
    )
    if window_end is None:
        return None
    window_start = window_end - timedelta(minutes=WINDOW_MINUTES - 1)
    if Phase2Prediction.objects.filter(
        household_id=household_id,
        model_version=model_version,
        window_start=window_start,
    ).exists():
        return None

    status = load_phase2_model_artifacts(model_name=model_name)
    if not status["loaded"]:
        return None

    records = list(
        WaterReading.objects.filter(
            household_id=household_id,
            timestamp__gte=window_start,
            timestamp__lt=window_end + timedelta(minutes=1),
        ).order_by("timestamp", "pk").values(
            "sensor_id", "timestamp", "flow_rate", "pressure_level",
            "water_volume", "sampling_interval", "leak_label",
        )
    )
    if not records:
        return _record_insufficient(
            household_id, window_start, window_end, "no_readings", model_version
        )

    sensor_ids = {row["sensor_id"] for row in records}
    if len(sensor_ids) != 1:
        return _record_insufficient(
            household_id, window_start, window_end, "multiple_sensors", model_version
        )

    features, reason = prepare_live_window(
        records,
        window_end,
        _scaler,
        gap_threshold_seconds=60,
        pressure_interpolation_limit_minutes=2,
    )
    if reason:
        return _record_insufficient(
            household_id, window_start, window_end, reason, model_version
        )

    try:
        score, is_anomalous = score_phase2_window(features)
    except ValueError:
        logger.exception("Phase 2 %s scoring failed for household %s", model_name, household_id)
        return _record_insufficient(
            household_id, window_start, window_end, "invalid_model_output", model_version
        )
    return _record_prediction(
        household_id, window_start, window_end, score, is_anomalous, model_version
    )


def _record_insufficient(household_id, window_start, window_end, reason, model_version):
    prediction, created = Phase2Prediction.objects.get_or_create(
        household_id=household_id,
        model_version=model_version,
        window_start=window_start,
        defaults={
            "window_end": window_end,
            "status": Phase2Prediction.Status.INSUFFICIENT,
            "mode": settings.AQUATRACK["ML_MODE"],
            "threshold": (
                _threshold
                if _threshold is not None
                else EXPECTED_THRESHOLDS[_configured_model_name()]
            ),
            "insufficiency_reason": reason,
        },
    )
    return prediction if created else None


def _record_prediction(
    household_id, window_start, window_end, score, is_anomalous, model_version
):
    prediction, created = Phase2Prediction.objects.get_or_create(
        household_id=household_id,
        model_version=model_version,
        window_start=window_start,
        defaults={
            "window_end": window_end,
            "status": Phase2Prediction.Status.SCORED,
            "mode": settings.AQUATRACK["ML_MODE"],
            "anomaly_score": score,
            "threshold": _threshold,
            "is_anomalous": is_anomalous,
        },
    )
    return prediction if created else None
