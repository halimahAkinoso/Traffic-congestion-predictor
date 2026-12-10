"""
Reproducible training script for the location-agnostic congestion model (v2).

Why a v2 model exists
---------------------
The original model (``traffic_congestion_model.pkl``, trained in
``03_model_training.ipynb``) one-hot encodes ``segment_id``. In the training
data 118,797 of 179,649 rows have a unique segment id, so the id acts as a
per-row identifier rather than a reusable road feature. For any location the
app geocodes (which never matches a training id) the original model returns
almost uniform class probabilities (~0.24-0.29) and predicts "Severe" for
nearly every input, regardless of hour, speed or density.

v2 keeps everything else identical to the notebook:
  * same cleaned dataset, same temporal 80/20 split
  * same quantile thresholds on ``congestion_index`` (from the training split)
  * same ColumnTransformer layout (numeric passthrough + OneHotEncoder)
  * same RandomForest settings (max_depth=15, min_samples_split=5,
    class_weight="balanced") except for the size controls below
and drops ``segment_id`` from the feature list.

Size controls: 100 trees with min_samples_leaf=50 instead of 200 unconstrained
trees. Measured on the same test split: 0.6823 accuracy vs 0.6870 for the full
size, but ~14 MB in memory instead of ~227 MB, which fits a 512 MB Render
instance.

It also writes ``traffic_baselines.json``: median speed / density / incident
rate per (day_of_week, hour) from the *training split only*. The API uses
these as clearly-labelled historical inputs when live traffic is unavailable.

Usage (from the project root):
    python ml/scripts/train.py
"""

from pathlib import Path
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = PROJECT_ROOT / "dataset" / "processed" / "traffic_cleaned.csv"
OUTPUT_DIRS = [PROJECT_ROOT / "ml" / "models", PROJECT_ROOT / "backend" / "models"]

LABELS = ["Low", "Moderate", "High", "Severe"]
NUMERIC = ["lat", "lon", "hour", "avg_speed_kmh", "density_veh_per_km",
           "incidents", "is_weekend", "is_peak_hour"]
CATEGORICAL = ["day_of_week", "time_of_day"]
N_ESTIMATORS = 100
MIN_SAMPLES_LEAF = 50
FEATURES = ["lat", "lon", "hour", "avg_speed_kmh", "density_veh_per_km",
            "incidents", "day_of_week", "is_weekend", "is_peak_hour", "time_of_day"]


def categorise(series, q1, q2, q3):
    return pd.cut(series, bins=[-np.inf, q1, q2, q3, np.inf], labels=LABELS)


def build_baselines(train_df: pd.DataFrame) -> dict:
    grouped = train_df.groupby(["day_of_week", "hour"]).agg(
        avg_speed_kmh=("avg_speed_kmh", "median"),
        density_veh_per_km=("density_veh_per_km", "median"),
        incident_rate=("incidents", "mean"),
        samples=("incidents", "size"),
    )
    table = {}
    for (day, hour), row in grouped.iterrows():
        table.setdefault(day, {})[str(int(hour))] = {
            "avg_speed_kmh": round(float(row.avg_speed_kmh), 1),
            "density_veh_per_km": round(float(row.density_veh_per_km), 1),
            "incident_rate": round(float(row.incident_rate), 3),
            "samples": int(row.samples),
        }
    return {
        "description": "Median traffic conditions per day_of_week and hour "
                       "from the model's training split. Historical, not live.",
        "source": "traffic_cleaned.csv (training split)",
        "period": [str(train_df.timestamp.min()), str(train_df.timestamp.max())],
        "table": table,
    }


def main():
    df = pd.read_csv(DATA_PATH)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df = df.sort_values("timestamp").reset_index(drop=True)

    split = int(len(df) * 0.8)
    train_df, test_df = df.iloc[:split].copy(), df.iloc[split:].copy()
    assert train_df.timestamp.max() < test_df.timestamp.min()

    q1, q2, q3 = (train_df.congestion_index.quantile(q) for q in (0.25, 0.5, 0.75))
    y_train = categorise(train_df.congestion_index, q1, q2, q3)
    y_test = categorise(test_df.congestion_index, q1, q2, q3)

    model = Pipeline([
        ("preprocessor", ColumnTransformer([
            ("numeric", "passthrough", NUMERIC),
            ("categorical", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
        ])),
        ("classifier", RandomForestClassifier(
            n_estimators=N_ESTIMATORS, max_depth=15, min_samples_split=5,
            min_samples_leaf=MIN_SAMPLES_LEAF,
            random_state=42, n_jobs=-1, class_weight="balanced",
        )),
    ])
    model.fit(train_df[FEATURES], y_train)
    pred = model.predict(test_df[FEATURES])

    acc = accuracy_score(y_test, pred)
    f1 = f1_score(y_test, pred, average="weighted")
    print(f"v2 accuracy: {acc:.4f}  weighted F1: {f1:.4f}")
    print(classification_report(y_test, pred, zero_division=0))

    metadata = {
        "model": "RandomForestClassifier",
        "version": "v2-location-agnostic",
        "target": "congestion_category",
        "classes": LABELS,
        "features": FEATURES,
        "dropped_features": ["segment_id"],
        "reason": "segment_id is unique per row for most records; with unseen ids "
                  "the v1 model produces near-uniform probabilities.",
        "train_size": len(train_df),
        "test_size": len(test_df),
        "congestion_thresholds": {"q1": float(q1), "q2": float(q2), "q3": float(q3)},
        "hyperparameters": {"n_estimators": N_ESTIMATORS, "max_depth": 15,
                            "min_samples_split": 5, "min_samples_leaf": MIN_SAMPLES_LEAF,
                            "class_weight": "balanced", "random_state": 42},
        "v1_comparison": {"accuracy": 0.4346, "weighted_f1": 0.3928},
        "accuracy": float(acc),
        "weighted_f1": float(f1),
    }
    baselines = build_baselines(train_df)

    for out in OUTPUT_DIRS:
        out.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, out / "traffic_congestion_model_v2.pkl", compress=3)
        (out / "model_metadata_v2.json").write_text(json.dumps(metadata, indent=4))
        (out / "traffic_baselines.json").write_text(json.dumps(baselines, indent=2))
    print("Saved v2 model, metadata and baselines to:", *OUTPUT_DIRS, sep="\n  ")


if __name__ == "__main__":
    main()
