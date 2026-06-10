from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List
import numpy as np
import scipy.signal as signal
import csv
import os
import json
from datetime import datetime

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Configuration ──────────────────────────────────────────────────
SAMPLING_RATE = 256  # Hz — standard for EEG
DATA_DIR = "data"
MODEL_DIR = "models"
CSV_FILE = os.path.join(DATA_DIR, "personal_eeg_data.csv")
VALID_LABELS = ["Relaxed", "Focused", "unknown"]  # Core labels — expanded dynamically

# ── Global State ───────────────────────────────────────────────────
current_label = "unknown"
latest_data = {
    "samples": [],
    "features": {
        "alpha": 0, "beta": 0, "theta": 0,
        "delta": 0, "gamma": 0,
        "variance": 0, "signal_quality": 0
    },
    "emotion": "unknown",
    "confidence": 0,
    "quality": {
        "quality": "bad", "std": 0, "clipping": 0,
        "noise_50hz": 0, "issues": [], "score": 0
    },
    "label": "unknown",
    "calibration_samples": {"Relaxed": 0, "Focused": 0, "unknown": 0},
}

# Ensure data directory exists
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(MODEL_DIR, exist_ok=True)


# ── Band Power Extraction ─────────────────────────────────────────
BANDS = {
    "delta": (0.5, 4),
    "theta": (4, 8),
    "alpha": (8, 13),
    "beta": (13, 30),
    "gamma": (30, 45),
}


def bandpower(data, sf, band):
    fft_vals = np.abs(np.fft.rfft(data)) ** 2
    fft_freq = np.fft.rfftfreq(len(data), 1.0 / sf)
    band_mask = (fft_freq >= band[0]) & (fft_freq <= band[1])
    return np.mean(fft_vals[band_mask]) if band_mask.any() else 0.0


def extract_features(samples: List[int]) -> dict:
    data = np.array(samples, dtype=float)

    # Remove DC offset (center around 0)
    data -= np.mean(data)

    # Apply bandpass filter (0.5-45 Hz) to remove noise outside EEG range
    nyquist = SAMPLING_RATE / 2
    low = 0.5 / nyquist
    high = 45 / nyquist
    # Clamp to valid range
    low = max(low, 0.001)
    high = min(high, 0.999)
    b, a = signal.butter(4, [low, high], btype='bandpass')
    filtered = signal.filtfilt(b, a, data)

    # Calculate band powers using Welch's method (more robust than simple FFT)
    from scipy.signal import welch
    freqs, psd = welch(filtered, fs=SAMPLING_RATE, nperseg=min(256, len(filtered)))

    powers = {}
    for name, band_range in BANDS.items():
        band_mask = (freqs >= band_range[0]) & (freqs <= band_range[1])
        powers[name] = np.mean(psd[band_mask]) if band_mask.any() else 0.0

    total = sum(powers.values()) + 1e-9
    normalized = {k: round(v / total * 100, 2) for k, v in powers.items()}

    return {
        **normalized,
        "variance": round(float(np.var(filtered)), 4),
    }


# ── Signal Quality Check ──────────────────────────────────────────
def check_signal_quality(samples: list) -> dict:
    data = np.array(samples, dtype=float)
    issues = []
    quality = "good"
    score = 100

    # Check if signal is flat (electrode fell off or no connection)
    # Raw ADC values should have some variation even with noise
    if np.std(data) < 5:
        issues.append("Flat signal — electrode may be detached")
        quality = "bad"
        score -= 50

    # Check if signal is clipping (saturated at 0 or 4095)
    clip_count = np.sum((data < 10) | (data > 4085))
    if clip_count > len(data) * 0.10:  # 10% threshold
        issues.append(f"Clipping detected ({clip_count} samples)")
        quality = "bad"
        score -= 30

    # Check for 50Hz power line noise
    fft_vals = np.abs(np.fft.rfft(data))
    fft_freq = np.fft.rfftfreq(len(data), 1.0 / SAMPLING_RATE)
    idx_50hz = np.argmin(np.abs(fft_freq - 50))
    total_power = np.sum(fft_vals)
    noise_50hz = fft_vals[idx_50hz] / (total_power + 1e-9)

    if noise_50hz > 0.5:  # More lenient threshold
        issues.append("High 50Hz interference")
        quality = "warn" if quality != "bad" else quality
        score -= 20

    # Check for movement artifacts (very high variance)
    # Raw ADC values typically range 1000-3000 for EEG
    if np.std(data) > 2000:
        issues.append("High variance — possible movement artifact")
        quality = "warn" if quality != "bad" else quality
        score -= 15

    score = max(0, score)

    return {
        "quality": quality,
        "std": round(float(np.std(data)), 2),
        "clipping": int(clip_count),
        "noise_50hz": round(float(noise_50hz * 100), 1),
        "issues": issues,
        "score": score,
    }


# ── Artifact Rejection ────────────────────────────────────────────
def is_valid_batch(samples: list, quality: dict) -> bool:
    if quality["quality"] == "bad":
        return False
    if quality["score"] < 30:
        return False
    return True


# ── Model Loading ─────────────────────────────────────────────────
def load_model():
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")
    if os.path.exists(model_path):
        import joblib
        model = joblib.load(model_path)
        le = joblib.load(le_path) if os.path.exists(le_path) else None
        return model, le
    return None, None


# ── API Endpoints ─────────────────────────────────────────────────
class EEGPayload(BaseModel):
    samples: List[int]
    timestamp: int


@app.post("/data")
async def receive_eeg(payload: EEGPayload):
    global latest_data

    quality = check_signal_quality(payload.samples)
    features = extract_features(payload.samples)
    features["signal_quality"] = quality["score"]

    emotion = "unknown"
    confidence = 0

    model, le = load_model()
    if model is not None:
        try:
            import pandas as pd
            alpha_beta_ratio = features["alpha"] / (features["beta"] + 0.1)
            theta_beta_ratio = features["theta"] / (features["beta"] + 0.1)
            high_freq_power = features["beta"] + features["gamma"]
            low_freq_power = features["alpha"] + features["theta"]
            X = pd.DataFrame([[
                features["alpha"], features["beta"], features["theta"],
                features["delta"], features["gamma"],
                features["variance"], features["signal_quality"],
                alpha_beta_ratio, theta_beta_ratio,
                high_freq_power, low_freq_power
            ]], columns=[
                "alpha", "beta", "theta", "delta", "gamma",
                "variance", "signal_quality",
                "alpha_beta_ratio", "theta_beta_ratio",
                "high_freq_power", "low_freq_power"
            ])
            pred = model.predict(X)[0]
            proba = model.predict_proba(X)[0]
            if isinstance(pred, (int, np.integer)) and le:
                emotion = le.inverse_transform([pred])[0]
            else:
                emotion = str(pred)
            confidence = round(float(max(proba)) * 100, 1)
        except Exception as e:
            import traceback
            print(f"[PREDICT ERROR] {e}")
            traceback.print_exc()

    latest_data = {
        "samples": payload.samples,
        "features": features,
        "emotion": emotion,
        "confidence": confidence,
        "quality": quality,
        "label": current_label,
        "calibration_samples": latest_data.get("calibration_samples", {lbl: 0 for lbl in VALID_LABELS}),
    }

    if is_valid_batch(payload.samples, quality):
        file_exists = os.path.exists(CSV_FILE)
        with open(CSV_FILE, "a", newline="") as f:
            writer = csv.writer(f)
            if not file_exists or os.path.getsize(CSV_FILE) == 0:
                writer.writerow([
                    "timestamp", "alpha_power", "beta_power", "theta_power",
                    "delta_power", "gamma_power", "raw_variance",
                    "signal_quality", "emotion_label"
                ])
            writer.writerow([
                datetime.now().isoformat(),
                features["alpha"], features["beta"], features["theta"],
                features["delta"], features["gamma"],
                features["variance"], quality["score"],
                current_label
            ])

        if current_label in latest_data["calibration_samples"]:
            latest_data["calibration_samples"][current_label] += 1

    return latest_data


@app.get("/latest")
async def get_latest():
    return latest_data


@app.post("/set_label/{emotion}")
async def set_label(emotion: str):
    global current_label, VALID_LABELS
    if emotion not in VALID_LABELS:
        VALID_LABELS.append(emotion)
    current_label = emotion
    return {"status": f"Label set to: {emotion}"}


@app.get("/status")
async def status():
    sample_counts = {}
    if os.path.exists(CSV_FILE):
        with open(CSV_FILE, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                lbl = row.get("emotion_label", "unknown")
                sample_counts[lbl] = sample_counts.get(lbl, 0) + 1

    return {
        "current_label": current_label,
        "valid_labels": VALID_LABELS,
        "sample_counts": sample_counts,
        "model_loaded": load_model()[0] is not None,
    }


from fastapi.responses import HTMLResponse


@app.get("/calibrate")
async def calibrate_page():
    return HTMLResponse("""
<!DOCTYPE html>
<html>
<head>
    <title>NeuroSense - Calibration</title>
    <style>
        body {
            background: #050810;
            color: #e8eaf6;
            font-family: '1Segoe UI', sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
        }
        .card {
            background: #0b0f1e;
            border: 1px solid #1a2240;
            border-radius: 20px;
            padding: 40px;
            max-width: 500px;
            text-align: center;
        }
        h1 {
            color: #00f0c8;
            font-size: 24px;
            margin-bottom: 20px;
        }
        .step {
            text-align: left;
            margin: 16px 0;
            padding: 12px 16px;
            background: rgba(0,0,0,0.3);
            border-radius: 12px;
            border-left: 3px solid #00f0c8;
        }
        .step-num {
            color: #00f0c8;
            font-weight: bold;
            margin-right: 8px;
        }
        code {
            background: rgba(0,240,200,0.1);
            padding: 4px 10px;
            border-radius: 6px;
            color: #00f0c8;
            font-family: 'Consolas', monospace;
            display: inline-block;
            margin: 8px 0;
        }
        .note {
            color: #4a5480;
            font-size: 13px;
            margin-top: 20px;
        }
    </style>
</head>
<body>
    <div class="card">
        <h1>Calibration Mode</h1>
        <div class="step">
            <span class="step-num">1.</span> Open a terminal in your project folder
        </div>
        <div class="step">
            <span class="step-num">2.</span> Run this command:
            <br><code>python calibrate.py</code>
        </div>
        <div class="step">
            <span class="step-num">3.</span> Pick a mode from the menu<br>
            Press ENTER to start recording<br>
            Press Ctrl+C to stop and save
        </div>
        <p class="note">
            Record as many samples as you want per mode.<br>
            New modes unlock as you collect more data.
        </p>
    </div>
</body>
</html>
""")


@app.get("/")
async def dashboard():
    return FileResponse("dashboard.html")