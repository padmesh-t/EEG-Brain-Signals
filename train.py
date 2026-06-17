import pandas as pd
import numpy as np
import os
import json
import logging
from typing import Dict, List, Any
from datetime import datetime
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.model_selection import train_test_split, cross_val_score
from sklearn.metrics import classification_report
from sklearn.preprocessing import LabelEncoder
import xgboost as xgb
import joblib

logger = logging.getLogger("neurosense.train")

BASE_FEATURES = [
    "alpha", "beta", "theta", "delta", "gamma",
    "variance", "signal_quality"
]
ENGINEERED_FEATURES = [
    "alpha_beta_ratio", "theta_beta_ratio",
    "high_freq_power", "low_freq_power"
]
ALL_FEATURES = BASE_FEATURES + ENGINEERED_FEATURES

MODEL_DIR = "models"
DATA_DIR = "data"


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["alpha_beta_ratio"] = df["alpha"] / (df["beta"] + 0.1)
    df["theta_beta_ratio"] = df["theta"] / (df["beta"] + 0.1)
    df["high_freq_power"] = df["beta"] + df["gamma"]
    df["low_freq_power"] = df["alpha"] + df["theta"]
    return df


def load_personal_data() -> pd.DataFrame:
    try:
        personal_files = [
            os.path.join(DATA_DIR, f)
            for f in os.listdir(DATA_DIR)
            if f.startswith("personal_eeg_") and f.endswith(".csv")
        ] if os.path.exists(DATA_DIR) else []
    except (OSError, PermissionError) as e:
        logger.warning(f"Could not list data directory: {e}")
        return pd.DataFrame()

    if not personal_files:
        return pd.DataFrame()

    dfs = []
    for fp in personal_files:
        try:
            df = pd.read_csv(fp)
            dfs.append(df)
        except (pd.errors.ParserError, OSError) as e:
            logger.warning(f"Skipping malformed CSV {fp}: {e}")

    if not dfs:
        return pd.DataFrame()

    combined = pd.concat(dfs, ignore_index=True)
    combined = combined[combined["emotion_label"] != "unknown"]
    combined = combined[combined["raw_variance"] < 10000]

    combined = combined.rename(columns={
        "alpha_power": "alpha",
        "beta_power": "beta",
        "theta_power": "theta",
        "delta_power": "delta",
        "gamma_power": "gamma",
        "raw_variance": "variance",
        "emotion_label": "emotion",
    })

    for col in BASE_FEATURES:
        if col not in combined.columns:
            combined[col] = 0.0

    return engineer_features(combined)


def train_and_evaluate(
    X_train: pd.DataFrame,
    X_test: pd.DataFrame,
    y_train: np.ndarray,
    y_test: np.ndarray,
    model,
    name: str,
    class_names: List[str] = None,
) -> Dict[str, Any]:
    model.fit(X_train, y_train)

    train_acc = model.score(X_train, y_train)
    test_acc = model.score(X_test, y_test)

    cv_scores = cross_val_score(model, X_train, y_train, cv=5)

    gap = train_acc - test_acc

    y_pred = model.predict(X_test)
    report = classification_report(y_test, y_pred, zero_division=0, target_names=class_names, output_dict=True)

    return {
        "name": name,
        "train_acc": round(train_acc, 4),
        "test_acc": round(test_acc, 4),
        "cv_mean": round(cv_scores.mean(), 4),
        "cv_std": round(cv_scores.std(), 4),
        "gap": round(gap, 4),
        "model": model,
        "report": report,
    }


def train_model() -> Dict[str, Any]:
    """Train models on personal EEG data. Returns structured result dict."""
    df_personal = load_personal_data()

    if df_personal.empty:
        return {
            "success": False,
            "error": "No training data found. Collect samples first using the calibration page.",
        }

    ALL_EMOTIONS = ["Relaxed", "Focused", "Positive", "Negative", "Calm", "Stressed"]
    df_combined = df_personal[df_personal["emotion"].isin(ALL_EMOTIONS)]

    if len(df_combined) < 10:
        return {
            "success": False,
            "error": f"Not enough data. Found {len(df_combined)} samples, need at least 10.",
        }

    X = df_combined[ALL_FEATURES]
    y = df_combined["emotion"]

    le = LabelEncoder()
    y_encoded = le.fit_transform(y)
    class_names = le.classes_.tolist()

    class_counts = np.bincount(y_encoded)
    can_stratify = all(c >= 2 for c in class_counts)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y_encoded, test_size=0.2, random_state=42,
        stratify=y_encoded if can_stratify else None
    )

    models = [
        (
            "Random Forest",
            RandomForestClassifier(
                n_estimators=300,
                max_depth=8,
                min_samples_split=10,
                min_samples_leaf=10,
                max_features="sqrt",
                class_weight="balanced",
                random_state=42,
            ),
        ),
        (
            "Gradient Boosting",
            GradientBoostingClassifier(
                n_estimators=200,
                max_depth=4,
                learning_rate=0.05,
                min_samples_split=10,
                min_samples_leaf=10,
                subsample=0.8,
                random_state=42,
            ),
        ),
        (
            "XGBoost",
            xgb.XGBClassifier(
                n_estimators=200,
                max_depth=4,
                learning_rate=0.05,
                reg_alpha=1.0,
                reg_lambda=1.0,
                subsample=0.8,
                colsample_bytree=0.8,
                min_child_weight=5,
                random_state=42,
                eval_metric="logloss",
            ),
        ),
    ]

    results = []
    for name, model in models:
        result = train_and_evaluate(X_train, X_test, y_train, y_test, model, name, class_names)
        results.append(result)

    best = max(results, key=lambda r: r["cv_mean"])

    os.makedirs(MODEL_DIR, exist_ok=True)
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    joblib.dump(best["model"], model_path)

    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")
    joblib.dump(le, le_path)

    metadata = {
        "model_name": best["name"],
        "features": ALL_FEATURES,
        "engineered_features": ENGINEERED_FEATURES,
        "cv_accuracy": best["cv_mean"],
        "cv_std": best["cv_std"],
        "train_test_gap": best["gap"],
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "classes": class_names,
        "trained_at": datetime.now().isoformat(),
    }
    meta_path = os.path.join(MODEL_DIR, "model_metadata.json")
    with open(meta_path, "w") as f:
        json.dump(metadata, f, indent=2)

    return {
        "success": True,
        "best_model": best["name"],
        "accuracy": best["cv_mean"],
        "cv_std": best["cv_std"],
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "classes": class_names,
        "models_compared": [
            {"name": r["name"], "accuracy": r["cv_mean"], "cv_std": r["cv_std"]}
            for r in results
        ],
        "saved_to": model_path,
    }


def main():
    result = train_model()
    if result["success"]:
        logger.info(f"Training complete — best: {result['best_model']}, accuracy: {result['accuracy']:.2%}")
        logger.info(f"Samples: {result['train_samples']} train + {result['test_samples']} test, classes: {result['classes']}")
        for m in result["models_compared"]:
            logger.info(f"  {m['name']}: {m['accuracy']:.2%} (+/- {m['cv_std']:.2%})")
        logger.info(f"Saved to: {result['saved_to']}")
    else:
        logger.error(f"Training failed: {result['error']}")


if __name__ == "__main__":
    main()
