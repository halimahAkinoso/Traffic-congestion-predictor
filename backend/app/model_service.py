from functools import lru_cache
from pathlib import Path
import json

import joblib
import pandas as pd

from app.config import settings


BASE_DIR = Path(__file__).resolve().parents[1]

MODEL_PATH = BASE_DIR / "models" / "traffic_congestion_model.pkl"

MODEL_FILES = {
    # Original notebook model (03_model_training.ipynb). Kept unchanged and
    # still used by the legacy POST /predict endpoint.
    "v1": ("traffic_congestion_model.pkl", "model_metadata.json"),
    # Same pipeline without segment_id (see ml/scripts/train.py for why).
    "v2": ("traffic_congestion_model_v2.pkl", "model_metadata_v2.json"),
}


@lru_cache(maxsize=2)
def load_model(version: str):
    model_file, meta_file = MODEL_FILES[version]
    model = joblib.load(BASE_DIR / "models" / model_file)
    meta = json.loads((BASE_DIR / "models" / meta_file).read_text(encoding="utf-8"))
    return model, meta


def active_version() -> str:
    return settings.model_version if settings.model_version in MODEL_FILES else "v2"


def predict_rows(rows: list[dict], version: str | None = None) -> list[dict]:
    """Predict a batch of feature rows; returns category, confidence, probabilities."""
    version = version or active_version()
    model, _ = load_model(version)
    frame = pd.DataFrame(rows)
    labels = model.predict(frame)
    probs = model.predict_proba(frame)
    classes = list(model.classes_)
    out = []
    for label, p in zip(labels, probs):
        out.append({
            "category": str(label),
            "confidence": round(float(max(p)), 4),
            "probabilities": {c: round(float(v), 4) for c, v in zip(classes, p)},
        })
    return out


def model_info(version: str | None = None) -> dict:
    version = version or active_version()
    _, meta = load_model(version)
    return {
        "version": version,
        "type": meta.get("model"),
        "accuracy": round(meta.get("accuracy", 0), 4),
        "weighted_f1": round(meta.get("weighted_f1", 0), 4),
        "features": meta.get("features"),
    }


def predict_congestion(data: dict):
    """Legacy endpoint behaviour, unchanged: full manual feature input, v1 model."""
    model, _ = load_model("v1")

    features = pd.DataFrame([{
        "segment_id": data["segment_id"],
        "lat": data["lat"],
        "lon": data["lon"],
        "hour": data["hour"],
        "avg_speed_kmh": data["avg_speed_kmh"],
        "density_veh_per_km": data["density_veh_per_km"],
        "incidents": data["incidents"],
        "day_of_week": data["day_of_week"],
        "is_weekend": data["is_weekend"],
        "is_peak_hour": data["is_peak_hour"],
        "time_of_day": data["time_of_day"],
    }])

    prediction = model.predict(features)[0]

    probabilities = model.predict_proba(features)[0]

    confidence = float(max(probabilities))

    return {
        "congestion_category": str(prediction),
        "confidence": round(confidence, 4)
    }
