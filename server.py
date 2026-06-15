from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request, Response, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from typing import List, Optional
import numpy as np
import scipy.signal as signal
import csv
import os
import json
import secrets
import time
import logging
import hashlib
from datetime import datetime, timedelta
from collections import defaultdict
from scipy.signal import iirnotch, butter, filtfilt, welch
from scipy.integrate import simpson

# ── Logging ────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("neurosense")

app = FastAPI(
    title="NeuroSense EEG",
    description="Brain-computer interface with emotion recognition and brain-auth",
    version="1.0.0",
)

# ── CORS ───────────────────────────────────────────────────────────
ALLOWED_ORIGINS = os.environ.get(
    "CORS_ORIGINS", "http://localhost:8000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ── Configuration Constants ────────────────────────────────────────
SAMPLING_RATE = 256
DATA_DIR = "data"
MODEL_DIR = "models"
CSV_FILE = os.path.join(DATA_DIR, "personal_eeg_data.csv")
VALID_LABELS = ["Relaxed", "Focused", "unknown"]

# Auth Configuration
MASTER_KEY = os.environ.get("NEUROSENSE_MASTER_KEY", "")
if not MASTER_KEY:
    logger.warning("NEUROSENSE_MASTER_KEY not set — master key auth disabled")

API_KEY = os.environ.get("NEUROSENSE_API_KEY", "")
if not API_KEY:
    logger.warning("NEUROSENSE_API_KEY not set — /data endpoint auth disabled (dev mode)")

BASELINE_FILE = os.path.join("brain-auth", "baseline.json")
AUTH_COLLECTION_SECONDS = 10
AUTH_MIN_SAMPLES = 100

# Session Configuration
SESSION_TTL_HOURS = int(os.environ.get("SESSION_TTL_HOURS", "1"))
MAX_SESSIONS = 100

# Rate Limiting
RATE_LIMIT_WINDOW = 60  # seconds
RATE_LIMIT_MAX_ATTEMPTS = 5

# Signal Quality Thresholds
FLAT_SIGNAL_STD_THRESHOLD = 5
CLIPPING_RATIO_THRESHOLD = 0.10
CLIPPING_LOW = 10
CLIPPING_HIGH = 4085
NOISE_50HZ_THRESHOLD = 0.5
HIGH_VARIANCE_THRESHOLD = 2000
MIN_QUALITY_SCORE = 30

# History
MAX_HISTORY = 10

# EEG Sample Validation
MIN_SAMPLE_VALUE = 0
MAX_SAMPLE_VALUE = 4095
MAX_BATCH_SIZE = 1024

# ── Global State ───────────────────────────────────────────────────
current_label = "unknown"
recent_history = []
latest_data_timestamp = 0

latest_data = {
    "samples": [],
    "features": {
        "alpha": 0, "beta": 0, "theta": 0,
        "delta": 0, "gamma": 0,
        "variance": 0, "signal_quality": 0,
    },
    "emotion": "unknown",
    "confidence": 0,
    "quality": {
        "quality": "bad", "std": 0, "clipping": 0,
        "noise_50hz": 0, "issues": [], "score": 0,
    },
    "label": "unknown",
    "calibration_samples": {"Relaxed": 0, "Focused": 0, "unknown": 0},
    "history": [],
}

# Auth State
sessions = {}
auth_collecting = False
auth_samples_buffer = []

# Rate Limit State: {ip: [(timestamp, ...)]}
rate_limit_store = defaultdict(list)

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(MODEL_DIR, exist_ok=True)


# ── Rate Limiting ──────────────────────────────────────────────────
def check_rate_limit(ip: str) -> bool:
    """Return True if request is allowed, False if rate limited."""
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW
    rate_limit_store[ip] = [t for t in rate_limit_store[ip] if t > cutoff]
    if len(rate_limit_store[ip]) >= RATE_LIMIT_MAX_ATTEMPTS:
        return False
    rate_limit_store[ip].append(now)
    return True


# ── Session Management ────────────────────────────────────────────
def create_session(method: str = "brain") -> str:
    if len(sessions) >= MAX_SESSIONS:
        oldest_token = min(sessions, key=lambda t: sessions[t].get("created_at", ""))
        del sessions[oldest_token]
        logger.info("Evicted oldest session (max sessions reached)")

    token = secrets.token_urlsafe(32)
    sessions[token] = {
        "authenticated": True,
        "method": method,
        "created_at": datetime.now().isoformat(),
        "expires_at": (datetime.now() + timedelta(hours=SESSION_TTL_HOURS)).isoformat(),
    }
    logger.info(f"Session created: method={method}, expires_in={SESSION_TTL_HOURS}h")
    return token


def is_authenticated(token: str) -> bool:
    if not token:
        return False
    session = sessions.get(token)
    if session is None:
        return False
    if not session.get("authenticated", False):
        return False
    expires_at = session.get("expires_at")
    if expires_at and datetime.fromisoformat(expires_at) < datetime.now():
        del sessions[token]
        logger.info("Session expired and removed")
        return False
    return True


def cleanup_expired_sessions():
    """Remove all expired sessions."""
    now = datetime.now()
    expired = [
        t for t, s in sessions.items()
        if s.get("expires_at") and datetime.fromisoformat(s["expires_at"]) < now
    ]
    for t in expired:
        del sessions[t]
    if expired:
        logger.info(f"Cleaned up {len(expired)} expired sessions")


# ── Band Power Extraction ─────────────────────────────────────────
BANDS = {
    "delta": (0.5, 4),
    "theta": (4, 8),
    "alpha": (8, 13),
    "beta": (13, 30),
    "gamma": (30, 45),
}


def extract_features(samples: List[int]) -> dict:
    data = np.array(samples, dtype=float)
    data -= np.mean(data)

    nyquist = SAMPLING_RATE / 2
    low = max(0.5 / nyquist, 0.001)
    high = min(45 / nyquist, 0.999)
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

    if np.std(data) < FLAT_SIGNAL_STD_THRESHOLD:
        issues.append("Flat signal — electrode may be detached")
        quality = "bad"
        score -= 50

    clip_count = np.sum((data < CLIPPING_LOW) | (data > CLIPPING_HIGH))
    if clip_count > len(data) * CLIPPING_RATIO_THRESHOLD:
        issues.append(f"Clipping detected ({clip_count} samples)")
        quality = "bad"
        score -= 30

    fft_vals = np.abs(np.fft.rfft(data))
    fft_freq = np.fft.rfftfreq(len(data), 1.0 / SAMPLING_RATE)
    idx_50hz = np.argmin(np.abs(fft_freq - 50))
    total_power = np.sum(fft_vals)
    noise_50hz = fft_vals[idx_50hz] / (total_power + 1e-9)

    if noise_50hz > NOISE_50HZ_THRESHOLD:
        issues.append("High 50Hz interference")
        quality = "warn" if quality != "bad" else quality
        score -= 20

    if np.std(data) > HIGH_VARIANCE_THRESHOLD:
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
    if quality["score"] < MIN_QUALITY_SCORE:
        return False
    return True


# ── Model Loading (cached) ────────────────────────────────────────
_cached_model = None
_cached_model_path = None


def load_model():
    global _cached_model, _cached_model_path
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")

    if _cached_model is not None and _cached_model_path == model_path:
        return _cached_model

    if os.path.exists(model_path):
        try:
            import joblib
            model = joblib.load(model_path)
            le = joblib.load(le_path) if os.path.exists(le_path) else None
            _cached_model = (model, le)
            _cached_model_path = model_path
            logger.info("Model loaded and cached")
            return model, le
        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            return None, None
    return None, None


# ── Auth Helpers ──────────────────────────────────────────────────
def load_baseline() -> Optional[dict]:
    if os.path.exists(BASELINE_FILE):
        try:
            with open(BASELINE_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            logger.error(f"Failed to load baseline: {e}")
            return None
    return None


def process_auth_signal(samples: list) -> dict:
    data = np.array(samples, dtype=float)
    data -= np.mean(data)

    b_notch, a_notch = iirnotch(50.0, 30.0, SAMPLING_RATE)
    signal_notched = filtfilt(b_notch, a_notch, data)

    b_band, a_band = butter(4, [4.0 / (0.5 * SAMPLING_RATE), 50.0 / (0.5 * SAMPLING_RATE)], btype='band')
    clean_signal = filtfilt(b_band, a_band, signal_notched)

    frequencies, psd = welch(clean_signal, SAMPLING_RATE, nperseg=min(int(SAMPLING_RATE * 2), len(clean_signal)))

    alpha_idx = np.logical_and(frequencies >= 8, frequencies <= 12)
    beta_idx = np.logical_and(frequencies >= 13, frequencies <= 30)

    alpha_power = float(simpson(y=psd[alpha_idx], x=frequencies[alpha_idx])) if alpha_idx.any() else 0.0
    beta_power = float(simpson(y=psd[beta_idx], x=frequencies[beta_idx])) if beta_idx.any() else 0.0

    return {"alpha_power": alpha_power, "beta_power": beta_power}


def check_auth(data: dict) -> dict:
    baseline = load_baseline()
    if baseline is None:
        return {"success": False, "error": "No baseline recorded. Run record_baseline.py first."}

    alpha_baseline = baseline["alpha_power"]
    beta_baseline = baseline["beta_power"]
    alpha_diff = abs(data["alpha_power"] - alpha_baseline) / (alpha_baseline + 1e-9)
    beta_diff = abs(data["beta_power"] - beta_baseline) / (beta_baseline + 1e-9)
    tolerance = baseline.get("tolerance", 0.30)

    granted = alpha_diff <= tolerance and beta_diff <= tolerance

    return {
        "success": granted,
        "alpha_power": round(data["alpha_power"], 2),
        "beta_power": round(data["beta_power"], 2),
        "alpha_baseline": alpha_baseline,
        "beta_baseline": beta_baseline,
        "alpha_diff": round(alpha_diff * 100, 1),
        "beta_diff": round(beta_diff * 100, 1),
        "tolerance": tolerance,
    }


# ── API Key Validation ────────────────────────────────────────────
def verify_api_key(x_api_key: Optional[str]) -> bool:
    """Validate API key for /data endpoint. Returns True if valid or if no key configured."""
    if not API_KEY:
        return True  # Dev mode — no auth required
    return x_api_key == API_KEY


# ── Auth API Endpoints ───────────────────────────────────────────
@app.post("/auth/start")
async def auth_start():
    global auth_collecting, auth_samples_buffer
    auth_samples_buffer = []
    auth_collecting = True
    logger.info("Brain auth collection started")
    return {"status": "collecting", "duration": AUTH_COLLECTION_SECONDS}


@app.post("/auth/verify")
async def auth_verify():
    global auth_collecting, auth_samples_buffer
    auth_collecting = False

    if len(auth_samples_buffer) < AUTH_MIN_SAMPLES:
        return {"success": False, "error": "Not enough data collected. Ensure ESP32 is sending data."}

    result = check_auth(process_auth_signal(auth_samples_buffer))

    if result["success"]:
        token = create_session("brain")
        logger.info("Brain auth succeeded")
        response = Response(
            content=json.dumps({"success": True, "token": token}),
            media_type="application/json",
        )
        response.set_cookie(
            "session_token", token,
            path="/",
            httponly=True,
            samesite="strict",
            max_age=SESSION_TTL_HOURS * 3600,
        )
        auth_samples_buffer = []
        return response
    else:
        logger.warning("Brain auth failed")

    auth_samples_buffer = []
    return result


@app.post("/auth/master-key")
async def auth_master_key(request: Request):
    client_ip = request.client.host if request.client else "unknown"

    if not MASTER_KEY:
        return {"success": False, "error": "Master key authentication is not configured"}

    if not check_rate_limit(client_ip):
        logger.warning(f"Rate limited master key attempt from {client_ip}")
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    key = body.get("key", "")
    if not key:
        return {"success": False, "error": "Key is required"}

    if key == MASTER_KEY:
        token = create_session("master")
        logger.info(f"Master key auth succeeded from {client_ip}")
        response = Response(
            content=json.dumps({"success": True, "token": token}),
            media_type="application/json",
        )
        response.set_cookie(
            "session_token", token,
            path="/",
            httponly=True,
            samesite="strict",
            max_age=SESSION_TTL_HOURS * 3600,
        )
        return response

    logger.warning(f"Invalid master key attempt from {client_ip}")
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
        logger.info("Session destroyed")

    response = Response(content='{"status":"logged out"}', media_type="application/json")
    response.delete_cookie(
        "session_token",
        path="/",
        httponly=True,
        samesite="strict",
    )
    return response


@app.post("/auth/baseline/start")
async def auth_baseline_start():
    global auth_collecting, auth_samples_buffer
    auth_samples_buffer = []
    auth_collecting = True
    logger.info("Baseline recording started")
    return {"status": "collecting"}


@app.post("/auth/baseline/stop")
async def auth_baseline_stop():
    global auth_collecting, auth_samples_buffer
    auth_collecting = False

    if len(auth_samples_buffer) < AUTH_MIN_SAMPLES:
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
    tmp_path = BASELINE_FILE + ".tmp"
    try:
        with open(tmp_path, "w") as f:
            json.dump(baseline, f, indent=2)
        os.replace(tmp_path, BASELINE_FILE)
        logger.info(f"Baseline saved: alpha={result['alpha_power']:.2f}, beta={result['beta_power']:.2f}")
    except IOError as e:
        logger.error(f"Failed to save baseline: {e}")
        return {"success": False, "error": "Failed to save baseline file"}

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


# ── Health Check ──────────────────────────────────────────────────
@app.get("/health")
async def health_check():
    cleanup_expired_sessions()
    model_loaded = load_model()[0] is not None
    return {
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "model_loaded": model_loaded,
        "active_sessions": len(sessions),
        "uptime_sample_count": latest_data.get("calibration_samples", {}),
    }


# ── EEG Data Endpoints ────────────────────────────────────────────
class EEGPayload(BaseModel):
    samples: List[int] = Field(..., max_length=MAX_BATCH_SIZE)
    timestamp: int

    @classmethod
    def validate_samples(cls, v):
        if not v:
            raise ValueError("samples cannot be empty")
        for s in v:
            if not (MIN_SAMPLE_VALUE <= s <= MAX_SAMPLE_VALUE):
                raise ValueError(f"sample value {s} out of range [{MIN_SAMPLE_VALUE}, {MAX_SAMPLE_VALUE}]")
        return v

    def model_post_init(self, __context):
        self.validate_samples(self.samples)


@app.post("/data")
async def receive_eeg(payload: EEGPayload, request: Request, x_api_key: Optional[str] = Header(None)):
    global latest_data, auth_samples_buffer, latest_data_timestamp

    # API key validation
    if not verify_api_key(x_api_key):
        client_ip = request.client.host if request.client else "unknown"
        logger.warning(f"Invalid API key from {client_ip}")
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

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
                logger.error(f"Prediction error: {e}", exc_info=True)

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
        try:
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
        except IOError as e:
            logger.error(f"Failed to write CSV: {e}")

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
    logger.info(f"Label set to: {emotion}")
    return {"status": f"Label set to: {emotion}"}


@app.get("/status")
async def status():
    sample_counts = {}
    if os.path.exists(CSV_FILE):
        try:
            with open(CSV_FILE, "r") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    lbl = row.get("emotion_label", "unknown")
                    sample_counts[lbl] = sample_counts.get(lbl, 0) + 1
        except IOError as e:
            logger.error(f"Failed to read CSV for status: {e}")

    return {
        "current_label": current_label,
        "valid_labels": VALID_LABELS,
        "sample_counts": sample_counts,
        "model_loaded": load_model()[0] is not None,
    }


@app.post("/train")
async def train_endpoint(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    sample_counts = {}
    if os.path.exists(CSV_FILE):
        try:
            with open(CSV_FILE, "r") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    lbl = row.get("emotion_label", "unknown")
                    sample_counts[lbl] = sample_counts.get(lbl, 0) + 1
        except IOError as e:
            logger.error(f"Failed to read CSV for train check: {e}")

    total = sum(v for k, v in sample_counts.items() if k != "unknown")
    if total < 50:
        return {"success": False, "error": f"Not enough data. Found {total} samples, need at least 50."}

    logger.info(f"Training started — {total} samples")
    try:
        import train
        result = train.train_model()

        global _cached_model
        _cached_model = None

        if result["success"]:
            logger.info(f"Training complete — best: {result['best_model']}, accuracy: {result['accuracy']:.2%}")
        else:
            logger.warning(f"Training failed: {result.get('error', 'unknown')}")

        return result
    except Exception as e:
        logger.error(f"Training error: {e}", exc_info=True)
        return {"success": False, "error": str(e)}
