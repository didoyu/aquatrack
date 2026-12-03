"""Runtime ML inference for the deployed AquaTrack anomaly model."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Tuple

import joblib
import numpy as np
from datetime import timedelta
from django.conf import settings


FEATURES = ("flow_rate", "pressure_level")
ARTIFACT_DIR = Path(__file__).resolve().parent.parent / "experiments" / "output" / "models"

_loaded = False
_model = None
_scaler = None
_threshold = None
_load_error = None
_model_name = None


def load_model_artifacts(force_reload: bool = False) -> dict:
    global _loaded, _model, _scaler, _threshold, _load_error, _model_name
    if _loaded and not force_reload:
        return {"loaded": _model is not None, "model": _model_name,
                "error": _load_error}

    _loaded = True
    try:
        _scaler = joblib.load(ARTIFACT_DIR / "standard_scaler.joblib")
        metadata = joblib.load(ARTIFACT_DIR / "model_metadata.joblib")
        selected = settings.AQUATRACK["ML_DEPLOYED_MODEL"]
        if selected not in metadata:
            raise ValueError(f"Selected model '{selected}' has no deployment metadata")
        _model_name = selected
        if selected == "Dense Autoencoder":
            from tensorflow import keras
            _model = keras.models.load_model(ARTIFACT_DIR / "dense_autoencoder.keras", compile=False)
        elif selected == "Isolation Forest":
            _model = joblib.load(ARTIFACT_DIR / "isolation_forest.joblib")
        elif selected == "One-Class SVM":
            _model = joblib.load(ARTIFACT_DIR / "one_class_svm.joblib")
        else:
            raise ValueError(f"Unsupported deployed model '{selected}'")
        _threshold = float(metadata[selected]["threshold"])
        if tuple(metadata[selected]["features"]) != FEATURES:
                raise ValueError("Deployed model feature ordering does not match backend features")
        _load_error = None
    except Exception as exc:
        _model = None
        _scaler = None
        _threshold = None
        _model_name = None
        _load_error = f"{type(exc).__name__}: {exc}"
    return {"loaded": _model is not None, "model": _model_name, "error": _load_error}


def predict_anomaly(reading) -> Optional[Tuple[bool, float]]:
    if not settings.AQUATRACK["EXPERIMENTAL_ML_ENABLED"]:
        return None
    status = load_model_artifacts()
    if not status["loaded"]:
        return None
    if reading.flow_rate is None or reading.pressure_level is None:
        return None
    window_minutes = settings.AQUATRACK["ML_WINDOW_MINUTES"]
    stride_minutes = settings.AQUATRACK["ML_STRIDE_MINUTES"]
    interval_seconds = settings.AQUATRACK["ML_EXPECTED_SAMPLING_INTERVAL_SECONDS"]
    qs = type(reading).objects.filter(
        household=reading.household,
        timestamp__lte=reading.timestamp,
        timestamp__gte=reading.timestamp - timedelta(minutes=window_minutes),
    ).exclude(flow_rate__isnull=True).exclude(pressure_level__isnull=True).order_by("-timestamp")[:window_minutes]
    rows = list(qs)
    if len(rows) < window_minutes:
        return None
    rows.reverse()
    timestamps = [r.timestamp for r in rows]
    if timestamps[-1] - timestamps[0] < timedelta(minutes=window_minutes - 1):
        return None
    for previous, current in zip(timestamps, timestamps[1:]):
        gap_seconds = (current - previous).total_seconds()
        if gap_seconds <= 0 or gap_seconds > interval_seconds * 2:
            return None
    if any(r.sampling_interval != interval_seconds for r in rows):
        return None
    features = np.asarray(
        [[float(r.flow_rate), float(r.pressure_level)] for r in rows],
        dtype=np.float32,
    )
    scaled = _scaler.transform(features)
    flattened = scaled.reshape(1, -1)
    if _model_name == "Dense Autoencoder":
        reconstructed = _model.predict(flattened, verbose=0)
        score = float(np.mean(np.square(flattened - reconstructed)))
    elif _model_name == "Isolation Forest":
        score = float(-_model.score_samples(flattened)[0])
    else:
        score = float(-_model.decision_function(flattened)[0])
    abnormal = score >= _threshold
    normalized_score = float(
        np.clip((score - _threshold) / max(_threshold, 1e-9) * 0.5 + 0.5, 0.0, 1.0)
    )
    return abnormal, normalized_score
