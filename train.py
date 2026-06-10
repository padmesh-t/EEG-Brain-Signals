import pandas as pd
import numpy as np
import os
import json
from datetime import datetime
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.model_selection import train_test_split, cross_val_score
from sklearn.metrics import classification_report
from sklearn.preprocessing import LabelEncoder
import xgboost as xgb
import joblib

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
SYNTHETIC_FILE = "synthetic_eeg.csv"


def engineer_features(df):
    df = df.copy()
    df["alpha_beta_ratio"] = df["alpha"] / (df["beta"] + 0.1)
    df["theta_beta_ratio"] = df["theta"] / (df["beta"] + 0.1)
    df["high_freq_power"] = df["beta"] + df["gamma"]
    df["low_freq_power"] = df["alpha"] + df["theta"]
    return df


def load_synthetic_data():
    if not os.path.exists(SYNTHETIC_FILE):
        print("Generating synthetic data...")
        from synthetic_data import generate_synthetic_data
        df = generate_synthetic_data(n_per_class=1500)
        df.to_csv(SYNTHETIC_FILE, index=False)
    else:
        df = pd.read_csv(SYNTHETIC_FILE)

    for col in BASE_FEATURES:
        if col not in df.columns:
            df[col] = 0.0
    if "emotion" not in df.columns:
        df["emotion"] = "unknown"
    return engineer_features(df)


def load_personal_data():
    personal_files = [
        os.path.join(DATA_DIR, f)
        for f in os.listdir(DATA_DIR)
        if f.startswith("personal_eeg_") and f.endswith(".csv")
    ] if os.path.exists(DATA_DIR) else []

    if not personal_files:
        print("No personal data found. Using synthetic only.")
        return pd.DataFrame()

    dfs = []
    for fp in personal_files:
        print(f"Loading: {fp}")
        df = pd.read_csv(fp)
        dfs.append(df)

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

    print(f"Personal samples: {len(combined)}")
    print(combined["emotion"].value_counts().to_string())
    return engineer_features(combined)


KAGGLE_FILE = "kaggle_eeg.csv"


def load_kaggle_data():
    if not os.path.exists(KAGGLE_FILE):
        print("Kaggle dataset not found. Run 'python load_kaggle.py' first.")
        return pd.DataFrame()

    df = pd.read_csv(KAGGLE_FILE)

    for col in BASE_FEATURES:
        if col not in df.columns:
            df[col] = 0.0

    valid_emotions = ["Positive", "Negative", "Relaxed", "Focused"]
    df = df[df["emotion"].isin(valid_emotions)]

    print(f"Kaggle samples: {len(df)}")
    print(df["emotion"].value_counts().to_string())
    return engineer_features(df)


def train_and_evaluate(X_train, X_test, y_train, y_test, model, name, class_names=None):
    model.fit(X_train, y_train)

    train_acc = model.score(X_train, y_train)
    test_acc = model.score(X_test, y_test)

    cv_scores = cross_val_score(model, X_train, y_train, cv=5)

    print(f"\n{'='*50}")
    print(f"  Model: {name}")
    print(f"{'='*50}")
    print(f"  Train Accuracy:       {train_acc:.2%}")
    print(f"  Test Accuracy:        {test_acc:.2%}")
    print(f"  CV Accuracy:          {cv_scores.mean():.2%} (+/- {cv_scores.std():.2%})")

    gap = train_acc - test_acc
    if gap > 0.10:
        print(f"  WARNING: Overfitting detected (gap: {gap:.2%})")
    elif gap < 0.03:
        print(f"  Good generalization (gap: {gap:.2%})")

    if test_acc > 0.95:
        print(f"  NOTE: High accuracy may indicate overfitting to synthetic patterns.")

    y_pred = model.predict(X_test)
    print(f"\n  Classification Report:")
    print(classification_report(y_test, y_pred, zero_division=0, target_names=class_names))

    return {
        "name": name,
        "train_acc": train_acc,
        "test_acc": test_acc,
        "cv_mean": cv_scores.mean(),
        "cv_std": cv_scores.std(),
        "gap": gap,
        "model": model,
    }


def main():
    print("Loading data...")
    df_personal = load_personal_data()

    dfs = []
    if not df_personal.empty:
        dfs.append(df_personal)
    else:
        print("No personal data — falling back to synthetic data.")
        dfs.append(load_synthetic_data())

    df_kaggle = load_kaggle_data()
    if not df_kaggle.empty:
        df_kaggle_filtered = df_kaggle[df_kaggle["emotion"] == "Relaxed"]
        if not df_kaggle_filtered.empty:
            dfs.append(df_kaggle_filtered)
            print(f"Added Kaggle Relaxed data: {len(df_kaggle_filtered)} samples")

    df_combined = pd.concat(dfs, ignore_index=True)
    df_combined = df_combined[df_combined["emotion"].isin(["Relaxed", "Focused"])]

    print(f"\nTotal samples: {len(df_combined)}")
    print(f"Features: {ALL_FEATURES}")

    X = df_combined[ALL_FEATURES]
    y = df_combined["emotion"]

    le = LabelEncoder()
    y_encoded = le.fit_transform(y)
    class_names = le.classes_.tolist()

    print(f"Classes: {class_names}")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y_encoded, test_size=0.2, random_state=42, stratify=y_encoded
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
    print(f"\n{'='*50}")
    print(f"  BEST MODEL: {best['name']}")
    print(f"  CV Accuracy: {best['cv_mean']:.2%}")
    print(f"  Train-Test Gap: {best['gap']:.2%}")
    print(f"{'='*50}")

    os.makedirs(MODEL_DIR, exist_ok=True)
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    joblib.dump(best["model"], model_path)
    print(f"\nModel saved to: {model_path}")

    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")
    joblib.dump(le, le_path)
    print(f"Label encoder saved to: {le_path}")

    metadata = {
        "model_name": best["name"],
        "features": ALL_FEATURES,
        "engineered_features": ENGINEERED_FEATURES,
        "cv_accuracy": round(best["cv_mean"], 4),
        "cv_std": round(best["cv_std"], 4),
        "train_test_gap": round(best["gap"], 4),
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "classes": class_names,
        "trained_at": datetime.now().isoformat(),
    }
    meta_path = os.path.join(MODEL_DIR, "model_metadata.json")
    with open(meta_path, "w") as f:
        json.dump(metadata, f, indent=2)
    print(f"Metadata saved to: {meta_path}")


if __name__ == "__main__":
    main()
