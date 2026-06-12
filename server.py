from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, HTMLResponse
from pydantic import BaseModel
from typing import List
import numpy as np
import scipy.signal as signal
import csv
import os
import json
import secrets
import time
from datetime import datetime
from scipy.signal import iirnotch, butter, filtfilt, welch
from scipy.integrate import simpson

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Configuration ──────────────────────────────────────────────────
SAMPLING_RATE = 256
DATA_DIR = "data"
MODEL_DIR = "models"
CSV_FILE = os.path.join(DATA_DIR, "personal_eeg_data.csv")
VALID_LABELS = ["Relaxed", "Focused", "unknown"]

# ── Auth Configuration ────────────────────────────────────────────
MASTER_KEY = "Infra2026"
BASELINE_FILE = os.path.join("brain-auth", "baseline.json")
AUTH_FS = 250.0
AUTH_COLLECTION_SECONDS = 10

# ── Global State ───────────────────────────────────────────────────
current_label = "unknown"
recent_history = []
MAX_HISTORY = 10

latest_data_timestamp = 0  # time.time() when last ESP32 data arrived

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
    "history": [],
}

# ── Auth State ────────────────────────────────────────────────────
sessions = {}
auth_collecting = False
auth_samples_buffer = []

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
    data -= np.mean(data)

    nyquist = SAMPLING_RATE / 2
    low = 0.5 / nyquist
    high = 45 / nyquist
    low = max(low, 0.001)
    high = min(high, 0.999)
    b, a = signal.butter(4, [low, high], btype='bandpass')
    filtered = signal.filtfilt(b, a, data)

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

    if np.std(data) < 5:
        issues.append("Flat signal — electrode may be detached")
        quality = "bad"
        score -= 50

    clip_count = np.sum((data < 10) | (data > 4085))
    if clip_count > len(data) * 0.10:
        issues.append(f"Clipping detected ({clip_count} samples)")
        quality = "bad"
        score -= 30

    fft_vals = np.abs(np.fft.rfft(data))
    fft_freq = np.fft.rfftfreq(len(data), 1.0 / SAMPLING_RATE)
    idx_50hz = np.argmin(np.abs(fft_freq - 50))
    total_power = np.sum(fft_vals)
    noise_50hz = fft_vals[idx_50hz] / (total_power + 1e-9)

    if noise_50hz > 0.5:
        issues.append("High 50Hz interference")
        quality = "warn" if quality != "bad" else quality
        score -= 20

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


def is_valid_batch(samples: list, quality: dict) -> bool:
    if quality["quality"] == "bad":
        return False
    if quality["score"] < 30:
        return False
    return True


def load_model():
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")
    if os.path.exists(model_path):
        import joblib
        model = joblib.load(model_path)
        le = joblib.load(le_path) if os.path.exists(le_path) else None
        return model, le
    return None, None


# ── Auth Helpers ──────────────────────────────────────────────────
def create_session(method: str = "brain") -> str:
    token = secrets.token_urlsafe(32)
    sessions[token] = {
        "authenticated": True,
        "method": method,
        "created_at": datetime.now().isoformat(),
    }
    return token


def is_authenticated(token: str) -> bool:
    if not token:
        return False
    session = sessions.get(token)
    return session is not None and session.get("authenticated", False)


def load_baseline() -> dict:
    if os.path.exists(BASELINE_FILE):
        with open(BASELINE_FILE, "r") as f:
            return json.load(f)
    return None


def process_auth_signal(samples: list) -> dict:
    data = np.array(samples, dtype=float)
    data -= np.mean(data)

    b_notch, a_notch = iirnotch(50.0, 30.0, AUTH_FS)
    signal_notched = filtfilt(b_notch, a_notch, data)

    b_band, a_band = butter(4, [4.0 / (0.5 * AUTH_FS), 50.0 / (0.5 * AUTH_FS)], btype='band')
    clean_signal = filtfilt(b_band, a_band, signal_notched)

    frequencies, psd = welch(clean_signal, AUTH_FS, nperseg=min(int(AUTH_FS * 2), len(clean_signal)))

    alpha_idx = np.logical_and(frequencies >= 8, frequencies <= 12)
    beta_idx = np.logical_and(frequencies >= 13, frequencies <= 30)

    alpha_power = float(simpson(y=psd[alpha_idx], x=frequencies[alpha_idx])) if alpha_idx.any() else 0.0
    beta_power = float(simpson(y=psd[beta_idx], x=frequencies[beta_idx])) if beta_idx.any() else 0.0

    return {"alpha_power": alpha_power, "beta_power": beta_power}


def check_auth(data: dict) -> dict:
    baseline = load_baseline()
    if baseline is None:
        return {"success": False, "error": "No baseline recorded. Run record_baseline.py first."}

    alpha_diff = abs(data["alpha_power"] - baseline["alpha_power"]) / (baseline["alpha_power"] + 1e-9)
    beta_diff = abs(data["beta_power"] - baseline["beta_power"]) / (baseline["beta_power"] + 1e-9)
    tolerance = baseline.get("tolerance", 0.30)

    granted = alpha_diff <= tolerance and beta_diff <= tolerance

    return {
        "success": granted,
        "alpha_power": round(data["alpha_power"], 2),
        "beta_power": round(data["beta_power"], 2),
        "alpha_baseline": baseline["alpha_power"],
        "beta_baseline": baseline["beta_power"],
        "alpha_diff": round(alpha_diff * 100, 1),
        "beta_diff": round(beta_diff * 100, 1),
        "tolerance": tolerance,
    }


# ── Auth API Endpoints ───────────────────────────────────────────
@app.post("/auth/start")
async def auth_start():
    global auth_collecting, auth_samples_buffer
    auth_samples_buffer = []
    auth_collecting = True
    return {"status": "collecting", "duration": AUTH_COLLECTION_SECONDS}


@app.post("/auth/verify")
async def auth_verify():
    global auth_collecting, auth_samples_buffer
    auth_collecting = False

    if len(auth_samples_buffer) < 100:
        return {"success": False, "error": "Not enough data collected. Ensure ESP32 is sending data."}

    result = check_auth(process_auth_signal(auth_samples_buffer))

    if result["success"]:
        token = create_session("brain")
        result["token"] = token

    auth_samples_buffer = []
    return result


@app.post("/auth/master-key")
async def auth_master_key(request: Request):
    body = await request.json()
    key = body.get("key", "")
    if key == MASTER_KEY:
        token = create_session("master")
        return {"success": True, "token": token}
    return {"success": False, "error": "Invalid master key"}


@app.get("/auth/status")
async def auth_status(request: Request):
    token = request.cookies.get("session_token")
    return {"authenticated": is_authenticated(token)}


@app.post("/auth/logout")
async def auth_logout(request: Request):
    token = request.cookies.get("session_token")
    if token and token in sessions:
        del sessions[token]
    response = Response(content='{"status":"logged out"}', media_type="application/json")
    response.delete_cookie("session_token", path="/")
    return response


@app.post("/auth/baseline/start")
async def auth_baseline_start():
    global auth_collecting, auth_samples_buffer
    auth_samples_buffer = []
    auth_collecting = True
    return {"status": "collecting"}


@app.post("/auth/baseline/stop")
async def auth_baseline_stop():
    global auth_collecting, auth_samples_buffer
    auth_collecting = False

    if len(auth_samples_buffer) < 100:
        return {"success": False, "error": "Not enough data collected. Ensure ESP32 is sending data."}

    result = process_auth_signal(auth_samples_buffer)
    result["success"] = True
    result["recorded_at"] = datetime.now().isoformat()
    result["samples_collected"] = len(auth_samples_buffer)

    baseline = {
        "alpha_power": result["alpha_power"],
        "beta_power": result["beta_power"],
        "tolerance": 0.30,
        "recorded_at": result["recorded_at"],
        "user": "default",
        "samples_collected": result["samples_collected"],
    }
    os.makedirs("brain-auth", exist_ok=True)
    with open(BASELINE_FILE, "w") as f:
        json.dump(baseline, f, indent=2)

    auth_samples_buffer = []
    return result


# ── Page Routes ───────────────────────────────────────────────────
@app.get("/login")
async def login_page():
    return FileResponse("auth.html")


@app.get("/dashboard")
async def dashboard_page(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse("dashboard.html")


@app.get("/")
async def root(request: Request):
    token = request.cookies.get("session_token")
    if is_authenticated(token):
        return RedirectResponse(url="/dashboard", status_code=302)
    return RedirectResponse(url="/login", status_code=302)


@app.get("/calibrate")
async def calibrate_page(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse("calibrate.html")


# ── EEG Data Endpoints ────────────────────────────────────────────
class EEGPayload(BaseModel):
    samples: List[int]
    timestamp: int


@app.post("/data")
async def receive_eeg(payload: EEGPayload):
    global latest_data, auth_samples_buffer, latest_data_timestamp
    latest_data_timestamp = time.time()

    if auth_collecting:
        auth_samples_buffer.extend(payload.samples)

    quality = check_signal_quality(payload.samples)
    features = extract_features(payload.samples)
    features["signal_quality"] = quality["score"]

    emotion = "unknown"
    confidence = 0

    if quality["quality"] != "bad":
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

    global recent_history
    if emotion != "unknown" and quality["quality"] != "bad":
        recent_history.insert(0, {
            "emotion": emotion,
            "confidence": confidence,
            "timestamp": datetime.now().isoformat(),
        })
        if len(recent_history) > MAX_HISTORY:
            recent_history = recent_history[:MAX_HISTORY]

    latest_data = {
        "samples": payload.samples,
        "features": features,
        "emotion": emotion,
        "confidence": confidence,
        "quality": quality,
        "label": current_label,
        "calibration_samples": latest_data.get("calibration_samples", {lbl: 0 for lbl in VALID_LABELS}),
        "history": recent_history,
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
    connected = (time.time() - latest_data_timestamp) < 3
    return {**latest_data, "connected": connected}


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
