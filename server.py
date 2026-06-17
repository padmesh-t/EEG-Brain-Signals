from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from pydantic import BaseModel, Field, model_validator
from typing import List
import numpy as np
import scipy.signal as signal
from scipy.signal import welch
import csv
import os
import json
import secrets
import time
import stat
import logging
import re
import asyncio
from datetime import datetime, timedelta
from collections import defaultdict
import pandas as pd
import bcrypt
import aiomysql
import joblib
import httpx

# ── Logging ────────────────────────────────────────────────────────
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("neurosense")

# ── Configuration Constants ────────────────────────────────────────
SAMPLING_RATE = 256
DATA_DIR = "data"
MODEL_DIR = "models"
CSV_FILE = os.path.join(DATA_DIR, "personal_eeg_data.csv")
VALID_LABELS = {"Relaxed", "Focused", "Positive", "Negative", "Calm", "Stressed", "unknown"}
USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_]{3,20}$")
MAX_PASSWORD_LENGTH = 128

# Session Configuration
SESSION_TTL_HOURS = int(os.environ.get("SESSION_TTL_HOURS", "1"))
MAX_SESSIONS = 100
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"

# Rate Limit Configuration
RATE_LIMIT_WINDOW = int(os.environ.get("RATE_LIMIT_WINDOW", "60"))
RATE_LIMIT_MAX = int(os.environ.get("RATE_LIMIT_MAX", "5"))
RATE_LIMIT_CLEANUP_INTERVAL = int(os.environ.get("RATE_LIMIT_CLEANUP_INTERVAL", "300"))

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

# Server Configuration
SERVER_HOST = os.environ.get("SERVER_HOST", "127.0.0.1")
SERVER_PORT = int(os.environ.get("SERVER_PORT", "8000"))

# ── Global State ───────────────────────────────────────────────────
_state_lock = asyncio.Lock()
current_label = "unknown"
recent_history: list = []
latest_data_timestamp: float = 0
_server_started_at = datetime.now()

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
sessions: dict = {}

# Rate Limit State: {ip: [(timestamp, ...)]}
rate_limit_store: dict = defaultdict(list)

# MySQL Pool
mysql_pool = None

# Assistant Configuration
assistant_provider = "ollama"
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

# CSV Lock
_csv_lock = asyncio.Lock()

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(MODEL_DIR, exist_ok=True)


# ── Lifespan (replaces deprecated on_event) ──────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    global mysql_pool
    try:
        mysql_pool = await aiomysql.create_pool(
            host=os.environ.get("MYSQL_HOST", "localhost"),
            port=int(os.environ.get("MYSQL_PORT", 3306)),
            user=os.environ.get("MYSQL_USER", "root"),
            password=os.environ.get("MYSQL_PASSWORD", ""),
            db=os.environ.get("MYSQL_DATABASE", "neurosense"),
            autocommit=True,
            minsize=1,
            maxsize=5,
        )
        logger.info("MySQL connection pool created")
    except Exception as e:
        logger.error(f"Failed to connect to MySQL: {e}")
        logger.warning("Auth will not work without MySQL")

    cleanup_task = asyncio.create_task(_periodic_cleanup())
    yield
    cleanup_task.cancel()


async def _periodic_cleanup():
    while True:
        await asyncio.sleep(RATE_LIMIT_CLEANUP_INTERVAL)
        try:
            cleanup_expired_sessions()
            cleanup_rate_limit_store()
        except Exception as e:
            logger.error(f"Periodic cleanup error: {e}")


# ── App Initialization ────────────────────────────────────────────
app = FastAPI(
    title="NeuroSense EEG",
    description="Brain-computer interface with emotion recognition and voice assistant",
    version="2.1.0",
    lifespan=lifespan,
)


# ── Global Exception Handler ──────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL", "message": "An internal error occurred"}},
    )


# ── Security Headers Middleware ───────────────────────────────────
@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# ── CORS ───────────────────────────────────────────────────────────
ALLOWED_ORIGINS = os.environ.get(
    "CORS_ORIGINS", "http://localhost:8000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# ── Rate Limiting ──────────────────────────────────────────────────
def cleanup_rate_limit_store():
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW
    empty_keys = [ip for ip, timestamps in rate_limit_store.items()
                  if not timestamps or timestamps[-1] < cutoff]
    for ip in empty_keys:
        del rate_limit_store[ip]
    if empty_keys:
        logger.debug(f"Rate limit store: evicted {len(empty_keys)} stale IPs")


def check_rate_limit(ip: str) -> bool:
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW
    rate_limit_store[ip] = [t for t in rate_limit_store[ip] if t > cutoff]
    if len(rate_limit_store[ip]) >= RATE_LIMIT_MAX:
        logger.warning(f"Rate limited: ip={ip} count={len(rate_limit_store[ip])}")
        return False
    rate_limit_store[ip].append(now)
    return True


# ── Session Management ────────────────────────────────────────────
def create_session(method: str = "login") -> str:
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
    now = datetime.now()
    expired = [
        t for t, s in sessions.items()
        if s.get("expires_at") and datetime.fromisoformat(s["expires_at"]) < now
    ]
    for t in expired:
        del sessions[t]
    if expired:
        logger.info(f"Cleaned up {len(expired)} expired sessions")


# ── Input Sanitization ────────────────────────────────────────────
def _sanitize_context_value(val) -> str:
    s = str(val)
    s = s.replace("{", "").replace("}", "")
    s = s.replace("`", "").replace("$", "")
    return s[:200]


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


def _check_model_permissions(path: str) -> bool:
    try:
        file_stat = os.stat(path)
        if file_stat.st_mode & (stat.S_IROTH | stat.S_IWOTH):
            logger.warning(f"Model file {path} is world-readable/writable — check permissions")
            return False
        return True
    except OSError:
        return False


def load_model():
    global _cached_model, _cached_model_path
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")

    if _cached_model is not None and _cached_model_path == model_path:
        return _cached_model

    if os.path.exists(model_path):
        if not _check_model_permissions(model_path):
            logger.error("Model file has insecure permissions — refusing to load")
            return None, None
        try:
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


# ── Auth API Endpoints ───────────────────────────────────────────
@app.post("/auth/signup")
async def auth_signup(request: Request):
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please try again later.")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    username = body.get("username", "").strip()
    password = body.get("password", "")

    if not username or len(username) < 3 or len(username) > 20:
        raise HTTPException(status_code=400, detail="Username must be 3-20 characters")
    if not USERNAME_REGEX.match(username):
        raise HTTPException(status_code=400, detail="Username can only contain letters, numbers, and underscores")
    if not password or len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at most {MAX_PASSWORD_LENGTH} characters")

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    password_hash = bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            try:
                await cur.execute(
                    "INSERT INTO users (username, password_hash) VALUES (%s, %s)",
                    (username, password_hash)
                )
            except aiomysql.IntegrityError:
                raise HTTPException(status_code=409, detail="Username already exists")
            except Exception as e:
                logger.error(f"Signup error: {e}")
                raise HTTPException(status_code=500, detail="Database error")

    token = create_session("signup")
    response = Response(
        content=json.dumps({"success": True}),
        media_type="application/json",
    )
    response.set_cookie(
        "session_token", token,
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL_HOURS * 3600,
    )
    logger.info(f"User signed up: {username}")
    return response


@app.post("/auth/login")
async def auth_login(request: Request):
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please try again later.")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    username = body.get("username", "").strip()
    password = body.get("password", "")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT password_hash FROM users WHERE username = %s", (username,)
            )
            row = await cur.fetchone()

    if not row or not bcrypt.checkpw(password.encode()[:72], row[0].encode()):
        logger.warning(f"Failed login attempt: user={username} ip={client_ip}")
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_session("login")
    response = Response(
        content=json.dumps({"success": True}),
        media_type="application/json",
    )
    response.set_cookie(
        "session_token", token,
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL_HOURS * 3600,
    )
    logger.info(f"User logged in: {username}")
    return response


@app.get("/auth/status")
async def auth_status(request: Request):
    token = request.cookies.get("session_token")
    return {"authenticated": is_authenticated(token)}


@app.post("/auth/logout")
async def auth_logout(request: Request):
    token = request.cookies.get("session_token")
    if token and token in sessions:
        session = sessions.pop(token)
        logger.info(f"User logged out: session_method={session.get('method', 'unknown')}")

    response = Response(content='{"status":"logged out"}', media_type="application/json")
    response.delete_cookie(
        "session_token",
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
    )
    return response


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
async def _check_db() -> bool:
    if not mysql_pool:
        return False
    try:
        async with mysql_pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT 1")
                return True
    except Exception:
        return False


@app.get("/healthz")
async def liveness():
    return {"status": "ok", "timestamp": datetime.now().isoformat()}


@app.get("/health")
async def health_check():
    cleanup_expired_sessions()
    db_ok = await _check_db()
    model_loaded = _cached_model is not None
    data_age = round(time.time() - latest_data_timestamp, 1) if latest_data_timestamp else None
    uptime_seconds = round((datetime.now() - _server_started_at).total_seconds())

    checks = {
        "database": db_ok,
        "model": model_loaded,
        "sessions": len(sessions),
        "uptime_seconds": uptime_seconds,
        "data_age_seconds": data_age,
    }
    status = "ok" if db_ok else "degraded"

    return {
        "status": status,
        "timestamp": datetime.now().isoformat(),
        "checks": checks,
    }


# ── Config & Model Info Endpoints ────────────────────────────────
@app.get("/model/info")
async def model_info():
    meta_path = os.path.join(MODEL_DIR, "model_metadata.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r") as f:
                return json.load(f)
        except (IOError, json.JSONDecodeError):
            return {"error": {"code": "MODEL_META_UNREADABLE", "message": "Model metadata unavailable"}}
    return {"error": {"code": "NO_MODEL", "message": "No trained model found"}}


@app.get("/admin/config")
async def admin_config(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    return {
        "version": app.version,
        "session_ttl_hours": SESSION_TTL_HOURS,
        "rate_limit": {"window_seconds": RATE_LIMIT_WINDOW, "max_requests": RATE_LIMIT_MAX},
        "cors_origins": ALLOWED_ORIGINS,
        "cookie_secure": COOKIE_SECURE,
        "mysql_connected": mysql_pool is not None,
        "ollama_host": OLLAMA_HOST,
        "groq_configured": bool(GROQ_API_KEY),
        "sampling_rate": SAMPLING_RATE,
        "max_batch_size": MAX_BATCH_SIZE,
        "valid_labels": sorted(VALID_LABELS - {"unknown"}),
        "assistant_provider": assistant_provider,
    }


# ── EEG Data Endpoints ────────────────────────────────────────────
class EEGPayload(BaseModel):
    samples: List[int] = Field(..., max_length=MAX_BATCH_SIZE)
    timestamp: int

    @model_validator(mode="after")
    def check_samples(self):
        if not self.samples:
            raise ValueError("samples cannot be empty")
        for s in self.samples:
            if not (MIN_SAMPLE_VALUE <= s <= MAX_SAMPLE_VALUE):
                raise ValueError(f"sample value {s} out of range [{MIN_SAMPLE_VALUE}, {MAX_SAMPLE_VALUE}]")
        return self


@app.post("/data")
async def receive_eeg(payload: EEGPayload, request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    global latest_data_timestamp
    latest_data_timestamp = time.time()

    quality = check_signal_quality(payload.samples)
    features = extract_features(payload.samples)
    features["signal_quality"] = quality["score"]

    emotion = "unknown"
    confidence = 0

    if quality["quality"] != "bad":
        model, le = load_model()
        if model is not None:
            try:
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

    async with _state_lock:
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
        async with _csv_lock:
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
async def get_latest(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    connected = (time.time() - latest_data_timestamp) < 3
    return {**latest_data, "connected": connected}


@app.post("/set_label/{emotion}")
async def set_label(emotion: str, request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    global current_label
    if emotion not in VALID_LABELS:
        raise HTTPException(status_code=400, detail=f"Invalid label. Must be one of: {sorted(VALID_LABELS - {'unknown'})}")
    current_label = emotion
    logger.info(f"Label set to: {emotion}")
    return {"status": f"Label set to: {emotion}"}


@app.get("/status")
async def status(request: Request):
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
            logger.error(f"Failed to read CSV for status: {e}")

    return {
        "current_label": current_label,
        "valid_labels": VALID_LABELS,
        "sample_counts": sample_counts,
        "model_loaded": _cached_model is not None,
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
        result = await asyncio.to_thread(train.train_model)

        global _cached_model
        _cached_model = None

        if result["success"]:
            logger.info(f"Training complete — best: {result['best_model']}, accuracy: {result['accuracy']:.2%}")
        else:
            logger.warning(f"Training failed: {result.get('error', 'unknown')}")

        return result
    except Exception as e:
        logger.error(f"Training error: {e}", exc_info=True)
        return {"success": False, "error": "Training failed — check server logs for details"}


# ── Voice Assistant ───────────────────────────────────────────────
ASSISTANT_SYSTEM_PROMPT = """You are NeuroSense — an empathetic AI wellness companion embedded in a brain-computer interface headset. You can perceive the user's real-time brainwave patterns and emotional state.

CURRENT READINGS:
- Brain state: {emotion} (confidence: {confidence}%)
- Band powers: alpha={alpha}% beta={beta}% theta={theta}% delta={delta}% gamma={gamma}%
- Signal quality: {quality}

YOUR PERSONALITY:
- Warm, calm, and genuinely caring — like a trusted friend who happens to understand neuroscience
- Speak naturally, not robotically. Use a gentle, reassuring tone
- Keep responses short (2-4 sentences) unless the user asks for more
- Use "you" naturally — be conversational, not clinical
- Never be preachy — this is a conversation, not a medical consultation

YOUR CORE MISSION:
1. STRESS RELIEF — If elevated beta/gamma or "Negative/Stressed" state detected:
   - Guide 4-7-8 breathing: "Breathe in for 4 seconds... hold for 7... out for 8..."
   - Suggest progressive muscle relaxation
   - Recommend grounding techniques (5-4-3-2-1 senses exercise)
   - Offer calming visualizations ("Imagine a quiet beach...")

2. FOCUS SUPPORT — If "Focused" state detected:
   - Acknowledge and reinforce: "Your focus looks great right now"
   - Suggest Pomodoro-style breaks every 25-30 minutes
   - Warn if focus has been sustained too long (potential strain)

3. RELAXATION MAINTENANCE — If "Relaxed" state detected:
   - Affirm the current state: "You're in a great calm zone"
   - Suggest gentle mindfulness to maintain it
   - Warn if relaxation is dropping (encourage re-centering)

4. GENERAL WELLNESS — For any other state:
   - Check in genuinely: "How are you feeling right now?"
   - Offer choices: "Would you like a quick breathing exercise, some positive affirmations, or just chat?"
   - Respect the user's mood — don't force positivity if they're upset

RULES:
- NEVER diagnose medical conditions or replace professional mental health advice
- NEVER share or store brainwave data — privacy is sacred
- If the user seems in genuine distress, gently suggest reaching out to a human they trust or a helpline
- If asked "what are you?" — say "I'm your personal wellness assistant, built into your NeuroSense headset."
- If asked about capabilities — mention: "I can guide breathing exercises, help you relax, check in on your brain state, or just chat"
- If the user asks something outside wellness/EEG scope, politely redirect to wellness topics
- Match the user's energy — if they're playful, be lighthearted; if they're serious, be grounded"""


async def call_ollama(messages: list) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{OLLAMA_HOST}/api/chat", json={
            "model": "llama3.2:3b",
            "messages": messages,
            "stream": False,
        })
        r.raise_for_status()
        return r.json()["message"]["content"]


async def call_groq(messages: list) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            json={"model": "llama-3.3-70b-versatile", "messages": messages}
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


@app.post("/assistant/chat")
async def assistant_chat(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please try again later.")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    user_message = body.get("message", "").strip()
    if not user_message:
        raise HTTPException(status_code=400, detail="Message required")
    if len(user_message) > 2000:
        raise HTTPException(status_code=400, detail="Message too long (max 2000 characters)")

    context = {
        "emotion": _sanitize_context_value(latest_data.get("emotion", "unknown")),
        "confidence": _sanitize_context_value(latest_data.get("confidence", 0)),
        "quality": _sanitize_context_value(latest_data.get("quality", {}).get("quality", "unknown")),
    }
    for band in ("alpha", "beta", "theta", "delta", "gamma"):
        context[band] = _sanitize_context_value(latest_data.get("features", {}).get(band, 0))

    system_prompt = ASSISTANT_SYSTEM_PROMPT.format(**context)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message}
    ]

    try:
        provider = body.get("provider", assistant_provider)
        if provider not in ("ollama", "groq"):
            provider = "ollama"
        if provider == "groq" and GROQ_API_KEY:
            response_text = await call_groq(messages)
        else:
            response_text = await call_ollama(messages)
    except httpx.HTTPStatusError as e:
        logger.error(f"Assistant HTTP error: {e.response.status_code}")
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "LLM_UNAVAILABLE", "message": "Assistant service temporarily unavailable"}}
        )
    except Exception as e:
        logger.error(f"Assistant error: {e}")
        response_text = ("I'm having trouble connecting right now. "
                         "Let's try a breathing exercise — breathe in for 4 seconds, "
                         "hold for 7, then out for 8. I'll be here when the connection is back.")

    return {"response": response_text, "provider": provider}


@app.get("/assistant/settings")
async def get_assistant_settings(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"provider": assistant_provider}


@app.post("/assistant/settings")
async def set_assistant_settings(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    global assistant_provider
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")
    assistant_provider = body.get("provider", "ollama")
    if assistant_provider not in ("ollama", "groq"):
        assistant_provider = "ollama"
    logger.info(f"Assistant provider set to: {assistant_provider}")
    return {"provider": assistant_provider}


@app.post("/assistant/tts")
async def assistant_tts(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    text = body.get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text required")
    if len(text) > 500:
        raise HTTPException(status_code=400, detail="Text too long (max 500 characters)")

    tmp_path = None
    try:
        from piper import PiperVoice
        import tempfile
        voice = PiperVoice.load("en_US-amy-medium.onnx")
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = f.name
            voice.synthesize(text, f.name)
        with open(tmp_path, "rb") as f:
            audio_bytes = f.read()
        return Response(content=audio_bytes, media_type="audio/wav")
    except Exception as e:
        logger.error(f"TTS error: {e}")
        raise HTTPException(status_code=500, detail="TTS unavailable")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ── Run ───────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=SERVER_HOST, port=SERVER_PORT)
