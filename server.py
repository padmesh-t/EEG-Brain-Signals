from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from typing import List, Optional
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

# ── Guardian Alert Configuration ────────────────────────────────
ALERT_ABNORMAL_EMOTIONS = {"Negative", "Stressed"}
SUSTAINED_THRESHOLD = 5          # consecutive readings to trigger sustained alert
ALERT_COOLDOWN_SECONDS = 300     # 5 minutes between alerts for same guardian+user+type

# In-memory state for sustained negative tracking
device_negative_consecutive: dict = {}  # device_id -> consecutive count

# In-memory dedup tracker: (guardian_id, user_id, alert_type) -> last_alert_timestamp
alert_cooldown_store: dict = {}

# VAPID keys for Web Push
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_CLAIMS_EMAIL = os.environ.get("VAPID_CLAIMS_EMAIL", "mailto:admin@neurosense.local")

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

# Device-specific live EEG data cache
device_eeg_data: dict = {}      # device_id -> latest EEG data dict
device_timestamps: dict = {}    # device_id -> last receive time

# Rate Limit State: {ip: [(timestamp, ...)]}
rate_limit_store: dict = defaultdict(list)

# MySQL Pool
mysql_pool = None

# Assistant Configuration
assistant_provider = "groq"
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

# ElevenLabs TTS (Cloud - Primary)
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICES = {
    "rachel": "21m00Tcm4TlvDq8ikWAM",
    "bella": "EXAVITQu4vr4xnSDxMaL",
    "domi": "AZnzlk1XvdvUeBnXmlld",
}

# Piper TTS (Local - Fallback)
PIPER_VOICES_DIR = os.environ.get("PIPER_VOICES_DIR", os.path.join(os.path.dirname(__file__), "piper_voices"))
PIPER_VOICES = {
    "amy": {"file": "en_US-amy-medium.onnx", "style": "soft"},
    "kristin": {"file": "en_US-kristin-medium.onnx", "style": "soft"},
    "ryan": {"file": "en_US-ryan-medium.onnx", "style": "neutral"},
    "danny": {"file": "en_US-danny-low.onnx", "style": "soft"},
}

# ElevenLabs quota tracking
ELEVENLABS_QUOTA = 10000
ELEVENLABS_CHARS_USED = 0
_elevenlabs_quota_lock = asyncio.Lock()

# CSV Lock
_csv_lock = asyncio.Lock()

# Training Lock (prevent concurrent training)
_training_lock = asyncio.Lock()

# Alert generation lock (prevent concurrent alert inserts for same device)
_alert_lock = asyncio.Lock()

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

        # Auto-create devices table if it doesn't exist
        try:
            async with mysql_pool.acquire() as conn:
                async with conn.cursor() as cur:
                    await cur.execute("""
                        CREATE TABLE IF NOT EXISTS devices (
                            id INT AUTO_INCREMENT PRIMARY KEY,
                            device_id VARCHAR(50) UNIQUE NOT NULL,
                            user_id VARCHAR(50) NOT NULL,
                            device_name VARCHAR(100) DEFAULT 'My EEG Device',
                            api_key VARCHAR(100) DEFAULT '',
                            is_online BOOLEAN DEFAULT FALSE,
                            last_seen TIMESTAMP NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            INDEX idx_devices_user (user_id)
                        )
                    """)
                    # Migration: add api_key column if missing
                    await cur.execute("SHOW COLUMNS FROM devices LIKE 'api_key'")
                    if not await cur.fetchone():
                        await cur.execute("ALTER TABLE devices ADD COLUMN api_key VARCHAR(100) NOT NULL DEFAULT ''")
                        logger.info("Migration: added api_key column to devices table")
            logger.info("Devices table ready")
        except Exception as e:
            logger.error(f"Failed to create devices table: {e}")

        # Auto-create guardian_alerts and push_subscriptions tables
        try:
            async with mysql_pool.acquire() as conn:
                async with conn.cursor() as cur:
                    await cur.execute("""
                        CREATE TABLE IF NOT EXISTS guardian_alerts (
                            alert_id INT AUTO_INCREMENT PRIMARY KEY,
                            guardian_id INT NOT NULL,
                            user_id VARCHAR(50) NOT NULL,
                            device_id VARCHAR(50) NOT NULL,
                            alert_type ENUM('immediate', 'sustained') NOT NULL,
                            emotion VARCHAR(20) NOT NULL,
                            confidence DECIMAL(5,1) DEFAULT 0.0,
                            message VARCHAR(255) NOT NULL,
                            is_read BOOLEAN DEFAULT FALSE,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE,
                            INDEX idx_alerts_guardian (guardian_id),
                            INDEX idx_alerts_guardian_unread (guardian_id, is_read),
                            INDEX idx_alerts_guardian_created (guardian_id, created_at DESC),
                            INDEX idx_alerts_user (user_id),
                            INDEX idx_alerts_dedup (guardian_id, user_id, alert_type, created_at)
                        )
                    """)
                    await cur.execute("""
                        CREATE TABLE IF NOT EXISTS push_subscriptions (
                            id INT AUTO_INCREMENT PRIMARY KEY,
                            guardian_id INT NOT NULL,
                            endpoint VARCHAR(512) NOT NULL,
                            p256dh VARCHAR(255) NOT NULL,
                            auth_key VARCHAR(255) NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            FOREIGN KEY (guardian_id) REFERENCES guardians(id) ON DELETE CASCADE,
                            UNIQUE KEY uq_push_endpoint (guardian_id, endpoint(255)),
                            INDEX idx_push_guardian (guardian_id)
                        )
                    """)
            logger.info("Guardian alerts and push subscription tables ready")
        except Exception as e:
            logger.error(f"Failed to create alert tables: {e}")
    except Exception as e:
        logger.error(f"Failed to connect to MySQL: {e}")
        logger.warning("Auth will not work without MySQL")

    cleanup_task = asyncio.create_task(_periodic_cleanup())
    yield
    cleanup_task.cancel()
    if mysql_pool:
        mysql_pool.close()
        await mysql_pool.wait_closed()
        logger.info("MySQL connection pool closed")


async def _periodic_cleanup():
    while True:
        await asyncio.sleep(RATE_LIMIT_CLEANUP_INTERVAL)
        try:
            cleanup_expired_sessions()
            cleanup_rate_limit_store()
            now = time.time()
            stale_cooldown = [k for k, v in alert_cooldown_store.items() if now - v > ALERT_COOLDOWN_SECONDS * 2]
            for k in stale_cooldown:
                alert_cooldown_store.pop(k, None)
        except Exception as e:
            logger.error(f"Periodic cleanup error: {e}")


# ── App Initialization ────────────────────────────────────────────
app = FastAPI(
    title="NeuroSense EEG",
    description="Brain-computer interface with emotion recognition and voice assistant",
    version="2.1.0",
    lifespan=lifespan,
)

# ── Static Files ───────────────────────────────────────────────
app.mount("/assets", StaticFiles(directory="assets"), name="assets")

@app.get("/common.css", include_in_schema=False)
async def serve_common_css():
    return FileResponse("common.css", media_type="text/css")

@app.get("/sw.js", include_in_schema=False)
async def serve_sw_js():
    return FileResponse("sw.js", media_type="application/javascript")

@app.get("/vapid-key.js", include_in_schema=False)
async def serve_vapid_key_js():
    if not VAPID_PRIVATE_KEY:
        return Response(content="self.VAPID_PUBLIC_KEY='';", media_type="application/javascript")
    try:
        from py_vapid import Vapid
        v = Vapid()
        v.private_key = VAPID_PRIVATE_KEY
        public_key = v.public_key
    except Exception:
        public_key = ""
    return Response(
        content=f"self.VAPID_PUBLIC_KEY='{public_key}';",
        media_type="application/javascript",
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
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'"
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


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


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
def create_session(
    method: str = "login",
    account_type: str = "user",
    account_id: Optional[int] = None,
    username: Optional[str] = None,
    user_id: Optional[str] = None,
) -> str:
    if len(sessions) >= MAX_SESSIONS:
        oldest_token = min(sessions, key=lambda t: sessions[t].get("created_at", ""))
        del sessions[oldest_token]
        logger.info("Evicted oldest session (max sessions reached)")

    token = secrets.token_urlsafe(32)
    sessions[token] = {
        "authenticated": True,
        "method": method,
        "account_type": account_type,
        "account_id": account_id,
        "username": username,
        "user_id": user_id,
        "created_at": datetime.now().isoformat(),
        "expires_at": (datetime.now() + timedelta(hours=SESSION_TTL_HOURS)).isoformat(),
    }
    logger.info(
        f"Session created: method={method}, account_type={account_type}, expires_in={SESSION_TTL_HOURS}h"
    )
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


def get_session_data(token: Optional[str]) -> Optional[dict]:
    if not token or not is_authenticated(token):
        return None
    return sessions.get(token)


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
            logger.warning(f"Model file {path} is world-readable/writable — consider tightening permissions")
        return True
    except OSError:
        return False


def _read_csv_sample_counts() -> dict:
    sample_counts = {}
    if os.path.exists(CSV_FILE):
        try:
            with open(CSV_FILE, "r") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    lbl = row.get("emotion_label", "unknown")
                    sample_counts[lbl] = sample_counts.get(lbl, 0) + 1
        except IOError as e:
            logger.error(f"Failed to read CSV: {e}")
    return sample_counts


# ── VAPID Key Initialization ───────────────────────────────────
def _get_vapid_instance():
    if not VAPID_PRIVATE_KEY:
        return None
    try:
        from py_vapid import Vapid
        v = Vapid()
        v.private_key = VAPID_PRIVATE_KEY
        return v
    except Exception:
        return None


# ── Guardian Alert Generation ──────────────────────────────────

async def _get_guardians_for_device(device_owner_user_id: str) -> list:
    if not mysql_pool:
        return []
    try:
        async with mysql_pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT m.guardian_id, g.full_name
                       FROM guardian_user_mapping m
                       JOIN guardians g ON m.guardian_id = g.id
                       WHERE m.user_id = %s""",
                    (device_owner_user_id,),
                )
                return await cur.fetchall()
    except Exception as e:
        logger.error(f"Failed to fetch guardians for user {device_owner_user_id}: {e}")
        return []


async def _is_in_cooldown(guardian_id: int, user_id: str, alert_type: str) -> bool:
    key = (guardian_id, user_id, alert_type)
    last_alert_time = alert_cooldown_store.get(key, 0)
    return (time.time() - last_alert_time) < ALERT_COOLDOWN_SECONDS


async def _record_cooldown(guardian_id: int, user_id: str, alert_type: str):
    key = (guardian_id, user_id, alert_type)
    alert_cooldown_store[key] = time.time()


async def _insert_alert(guardian_id: int, user_id: str, device_id: str, alert_type: str, emotion: str, confidence: float, message: str) -> bool:
    if not mysql_pool:
        return False
    try:
        async with mysql_pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """INSERT INTO guardian_alerts
                       (guardian_id, user_id, device_id, alert_type, emotion, confidence, message)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (guardian_id, user_id, device_id, alert_type, emotion, confidence, message),
                )
        return True
    except Exception as e:
        logger.error(f"Failed to insert alert: {e}")
        return False


async def _send_push_notification(guardian_id: int, title: str, body: str, url: str):
    if not VAPID_PRIVATE_KEY or not mysql_pool:
        return
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        logger.debug("pywebpush not installed — skipping push")
        return
    try:
        async with mysql_pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT endpoint, p256dh, auth_key FROM push_subscriptions WHERE guardian_id = %s",
                    (guardian_id,),
                )
                subscriptions = await cur.fetchall()
        for sub in subscriptions:
            endpoint, p256dh, auth_key = sub
            subscription_info = {
                "endpoint": endpoint,
                "keys": {"p256dh": p256dh, "auth": auth_key},
            }
            try:
                webpush(
                    subscription_info=subscription_info,
                    data=json.dumps({"title": title, "body": body, "url": url}),
                    vapid_private_key=VAPID_PRIVATE_KEY,
                    vapid_claims={"sub": VAPID_CLAIMS_EMAIL},
                )
            except WebPushException as e:
                logger.warning(f"Push failed for endpoint {endpoint[:50]}...: {e}")
                try:
                    async with mysql_pool.acquire() as conn:
                        async with conn.cursor() as cur:
                            await cur.execute(
                                "DELETE FROM push_subscriptions WHERE guardian_id = %s AND endpoint = %s",
                                (guardian_id, endpoint),
                            )
                except Exception:
                    pass
    except Exception as e:
        logger.error(f"Push notification error: {e}")


async def process_guardian_alerts(device_id: str, device_owner_user_id: str, emotion: str, confidence: float):
    is_abnormal = emotion in ALERT_ABNORMAL_EMOTIONS

    # Track consecutive negative readings
    consecutive = device_negative_consecutive.get(device_id, 0)
    if is_abnormal:
        consecutive += 1
    else:
        consecutive = 0
    device_negative_consecutive[device_id] = consecutive

    # Fetch guardians
    guardians = await _get_guardians_for_device(device_owner_user_id)
    if not guardians:
        return

    # Determine alert type
    alert_to_create = None
    if consecutive == 1 and is_abnormal:
        alert_to_create = {
            "type": "immediate",
            "message": f"{emotion} state detected. Confidence: {confidence:.0f}%",
        }
    elif consecutive == SUSTAINED_THRESHOLD and is_abnormal:
        alert_to_create = {
            "type": "sustained",
            "message": f"Sustained {emotion} state ({SUSTAINED_THRESHOLD}+ consecutive readings). Immediate attention may be needed.",
        }

    if not alert_to_create:
        return

    async with _alert_lock:
        for guardian_id, guardian_name in guardians:
            if await _is_in_cooldown(guardian_id, device_owner_user_id, alert_to_create["type"]):
                continue
            success = await _insert_alert(
                guardian_id, device_owner_user_id, device_id,
                alert_to_create["type"], emotion, confidence,
                alert_to_create["message"],
            )
            if success:
                await _record_cooldown(guardian_id, device_owner_user_id, alert_to_create["type"])
                # Get username for push
                username = device_owner_user_id
                try:
                    async with mysql_pool.acquire() as conn:
                        async with conn.cursor() as cur:
                            await cur.execute(
                                "SELECT username FROM users WHERE user_id = %s",
                                (device_owner_user_id,),
                            )
                            row = await cur.fetchone()
                            if row:
                                username = row[0]
                except Exception:
                    pass
                push_body = alert_to_create["message"]
                push_url = f"/guardian/dashboard?user_id={device_owner_user_id}&device_id={device_id}"
                asyncio.create_task(
                    _send_push_notification(guardian_id, "NeuroSense Alert", push_body, push_url)
                )

    # Periodic cleanup of stale cooldown entries
    now = time.time()
    stale = [k for k, v in alert_cooldown_store.items() if now - v > ALERT_COOLDOWN_SECONDS * 2]
    for k in stale:
        alert_cooldown_store.pop(k, None)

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
    client_ip = get_client_ip(request)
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
    if len(password.encode()) > 72:
        raise HTTPException(status_code=400, detail="Password must be at most 72 bytes (bcrypt limit)")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at most {MAX_PASSWORD_LENGTH} characters")

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            try:
                while True:
                    user_id = f"USR-{secrets.token_hex(3).upper()}"
                    await cur.execute("SELECT id FROM users WHERE user_id = %s", (user_id,))
                    if not await cur.fetchone():
                        break

                await cur.execute(
                    "INSERT INTO users (user_id, username, password_hash) VALUES (%s, %s, %s)",
                    (user_id, username, password_hash)
                )
                row_id = cur.lastrowid
            except aiomysql.IntegrityError:
                raise HTTPException(status_code=409, detail="Username already exists")
            except Exception as e:
                logger.error(f"Signup error: {e}")
                raise HTTPException(status_code=500, detail="Database error")

    token = create_session(
        method="signup",
        account_type="user",
        account_id=row_id,
        username=username,
        user_id=user_id,
    )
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
    logger.info(f"User signed up: {username} (ID: {user_id})")
    return response


@app.post("/auth/login")
async def auth_login(request: Request):
    client_ip = get_client_ip(request)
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
                "SELECT id, user_id, password_hash FROM users WHERE username = %s", (username,)
            )
            row = await cur.fetchone()

    if not row or not bcrypt.checkpw(password.encode()[:72], row[2].encode()):
        logger.warning(f"Failed login attempt: user={username} ip={client_ip}")
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_session(
        method="login",
        account_type="user",
        account_id=row[0],
        username=username,
        user_id=row[1],
    )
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
async def auth_status(request: Request, role: Optional[str] = None):
    if role == "guardian":
        token = request.cookies.get("session_token_guardian")
    elif role == "user":
        token = request.cookies.get("session_token")
    else:
        token = request.cookies.get("session_token") or request.cookies.get("session_token_guardian")
    return {"authenticated": is_authenticated(token)}


@app.post("/auth/logout")
async def auth_logout(request: Request):
    token = request.cookies.get("session_token")
    if token and token in sessions:
        session = sessions.pop(token)
        logger.info(f"User logged out: session_method={session.get('method', 'unknown')}")

    token_guardian = request.cookies.get("session_token_guardian")
    if token_guardian and token_guardian in sessions:
        del sessions[token_guardian]
        logger.info("Guardian session destroyed")

    response = Response(content='{"status":"logged out"}', media_type="application/json")
    response.delete_cookie(
        "session_token",
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
    )
    response.delete_cookie(
        "session_token_guardian",
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
    )
    return response


@app.get("/auth/me")
async def auth_me(request: Request, role: Optional[str] = None):
    if role == "guardian":
        token = request.cookies.get("session_token_guardian")
    elif role == "user":
        token = request.cookies.get("session_token")
    else:
        token = request.cookies.get("session_token")
        if not token or not is_authenticated(token):
            token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {
        "authenticated": True,
        "username": session_data.get("username"),
        "user_id": session_data.get("user_id"),
        "account_type": session_data.get("account_type"),
        "account_id": session_data.get("account_id"),
    }


# ── Page Routes ───────────────────────────────────────────────────
@app.get("/login")
async def login_page(request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if session_data and session_data.get("account_type") == "user":
        return RedirectResponse(url="/devices", status_code=302)
    return FileResponse("auth.html")


@app.get("/devices")
async def devices_page(request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse("devices.html")


@app.get("/dashboard")
async def dashboard_page(request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse("dashboard.html")


@app.get("/")
async def root(request: Request):
    token_user = request.cookies.get("session_token")
    session_user = get_session_data(token_user)
    if session_user and session_user.get("account_type") == "user":
        return RedirectResponse(url="/devices", status_code=302)

    token_guardian = request.cookies.get("session_token_guardian")
    session_guardian = get_session_data(token_guardian)
    if session_guardian and session_guardian.get("account_type") == "guardian":
        return RedirectResponse(url="/guardian/people", status_code=302)

    return RedirectResponse(url="/login", status_code=302)


@app.get("/calibrate")
async def calibrate_page(request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse("calibrate.html")


@app.get("/guardian/login")
async def guardian_login_page(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if session_data and session_data.get("account_type") == "guardian":
        return RedirectResponse(url="/guardian/people", status_code=302)
    return FileResponse("guardian_auth.html")


@app.get("/guardian/people")
async def guardian_people_page(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        return RedirectResponse(url="/guardian/login", status_code=302)
    return FileResponse("guardian_people.html")


@app.get("/guardian/person")
async def guardian_person_page(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        return RedirectResponse(url="/guardian/login", status_code=302)
    return FileResponse("guardian_person.html")


@app.get("/guardian/dashboard")
async def guardian_dashboard_page(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        return RedirectResponse(url="/guardian/login", status_code=302)
    if not request.query_params.get("user_id"):
        return RedirectResponse(url="/guardian/people", status_code=302)
    return FileResponse("guardian_dashboard.html")


# ── Guardian Auth API Endpoints ────────────────────────────────────
@app.post("/auth/guardian/signup")
async def auth_guardian_signup(request: Request):
    client_ip = get_client_ip(request)
    if not check_rate_limit(client_ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please try again later.")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    username = body.get("username", "").strip()
    password = body.get("password", "")
    full_name = body.get("full_name", "").strip()
    email = body.get("email", "").strip()
    phone = body.get("phone", "").strip()

    if not username or len(username) < 3 or len(username) > 50:
        raise HTTPException(status_code=400, detail="Username must be 3-50 characters")
    if not USERNAME_REGEX.match(username):
        raise HTTPException(status_code=400, detail="Username can only contain letters, numbers, and underscores")
    if not password or len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    if len(password.encode()) > 72:
        raise HTTPException(status_code=400, detail="Password must be at most 72 bytes (bcrypt limit)")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at most {MAX_PASSWORD_LENGTH} characters")
    if not full_name or not email or not phone:
        raise HTTPException(status_code=400, detail="All personal details are required")

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            try:
                await cur.execute(
                    "INSERT INTO guardians (username, password_hash, full_name, email, phone) VALUES (%s, %s, %s, %s, %s)",
                    (username, password_hash, full_name, email, phone)
                )
                guardian_id = cur.lastrowid
            except aiomysql.IntegrityError:
                raise HTTPException(status_code=409, detail="Username already exists")
            except Exception as e:
                logger.error(f"Guardian signup error: {e}")
                raise HTTPException(status_code=500, detail="Database error")

    token = create_session(
        method="signup",
        account_type="guardian",
        account_id=guardian_id,
        username=username,
    )
    response = Response(
        content=json.dumps({"success": True}),
        media_type="application/json",
    )
    response.set_cookie(
        "session_token_guardian", token,
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL_HOURS * 3600,
    )
    logger.info(f"Guardian signed up: {username}")
    return response


@app.post("/auth/guardian/login")
async def auth_guardian_login(request: Request):
    client_ip = get_client_ip(request)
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
                "SELECT id, password_hash FROM guardians WHERE username = %s", (username,)
            )
            row = await cur.fetchone()

    if not row or not bcrypt.checkpw(password.encode()[:72], row[1].encode()):
        logger.warning(f"Failed guardian login attempt: user={username} ip={client_ip}")
        raise HTTPException(status_code=401, detail="Invalid username or password")

    guardian_id = row[0]
    token = create_session(
        method="login",
        account_type="guardian",
        account_id=guardian_id,
        username=username,
    )
    response = Response(
        content=json.dumps({"success": True}),
        media_type="application/json",
    )
    response.set_cookie(
        "session_token_guardian", token,
        path="/",
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL_HOURS * 3600,
    )
    logger.info(f"Guardian logged in: {username}")
    return response


# ── Guardian Connection API Endpoints ──────────────────────────────
@app.get("/api/guardian/search_user")
async def guardian_search_user(user_id: str, request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT username, user_id FROM users WHERE user_id = %s OR username = %s", (user_id, user_id)
            )
            user_row = await cur.fetchone()
            if not user_row:
                raise HTTPException(status_code=404, detail="User not found")

            username = user_row[0]
            matched_user_id = user_row[1]
            guardian_id = session_data.get("account_id")

            await cur.execute(
                "SELECT status, request_id FROM guardian_requests WHERE guardian_id = %s AND user_id = %s",
                (guardian_id, matched_user_id)
            )
            req_row = await cur.fetchone()
            req_status = req_row[0] if req_row else None
            req_id = req_row[1] if req_row else None

            await cur.execute(
                "SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = %s AND user_id = %s",
                (guardian_id, matched_user_id)
            )
            map_row = await cur.fetchone()
            is_connected = map_row is not None

            return {
                "username": username,
                "user_id": matched_user_id,
                "request_status": req_status,
                "request_id": req_id,
                "is_connected": is_connected,
            }


@app.get("/api/guardian/connected_users")
async def guardian_get_connected_users(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")

    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT m.user_id, u.username, m.created_at
                   FROM guardian_user_mapping m
                   JOIN users u ON m.user_id = u.user_id
                   WHERE m.guardian_id = %s
                   ORDER BY m.created_at DESC""",
                (guardian_id,),
            )
            rows = await cur.fetchall()
            users = []
            for r in rows:
                users.append({
                    "user_id": r[0],
                    "username": r[1],
                    "connected_at": r[2].isoformat() if r[2] else None,
                })
            return users


@app.get("/api/guardian/user_devices")
async def guardian_get_user_devices(user_id: str, request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")

    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = %s AND user_id = %s",
                (guardian_id, user_id),
            )
            if not await cur.fetchone():
                raise HTTPException(status_code=403, detail="Access denied")

            await cur.execute(
                """SELECT device_id, device_name, is_online, last_seen
                   FROM devices WHERE user_id = %s ORDER BY created_at DESC""",
                (user_id,),
            )
            rows = await cur.fetchall()
            devices = []
            for r in rows:
                last_seen_ts = r[3]
                is_online = False
                if last_seen_ts:
                    try:
                        seen_dt = last_seen_ts if isinstance(last_seen_ts, datetime) else datetime.fromisoformat(str(last_seen_ts))
                        is_online = (datetime.now() - seen_dt).total_seconds() < 5
                    except Exception:
                        is_online = False
                devices.append({
                    "device_id": r[0],
                    "device_name": r[1],
                    "is_online": is_online,
                    "last_seen": r[3].isoformat() if r[3] else None,
                })
            return devices


class ConnectionRequestPayload(BaseModel):
    user_id: str


@app.post("/api/guardian/send_request")
async def guardian_send_request(payload: ConnectionRequestPayload, request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")

    guardian_id = session_data.get("account_id")
    user_id = payload.user_id

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT id FROM users WHERE user_id = %s", (user_id,))
            if not await cur.fetchone():
                raise HTTPException(status_code=404, detail="User not found")

            await cur.execute(
                "SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = %s AND user_id = %s",
                (guardian_id, user_id),
            )
            if await cur.fetchone():
                raise HTTPException(status_code=400, detail="Already connected with this user")

            await cur.execute(
                "SELECT request_id, status FROM guardian_requests WHERE guardian_id = %s AND user_id = %s",
                (guardian_id, user_id),
            )
            req = await cur.fetchone()
            if req:
                if req[1] == "pending":
                    return {"success": True, "message": "Request already pending", "request_id": req[0]}
                elif req[1] == "accepted":
                    return {"success": True, "message": "Already connected", "request_id": req[0]}
                else:
                    await cur.execute(
                        "UPDATE guardian_requests SET status = 'pending' WHERE request_id = %s",
                        (req[0],),
                    )
                    return {"success": True, "message": "Connection request re-sent", "request_id": req[0]}

            await cur.execute(
                "INSERT INTO guardian_requests (guardian_id, user_id, status) VALUES (%s, %s, 'pending')",
                (guardian_id, user_id),
            )
            return {"success": True, "message": "Connection request sent successfully", "request_id": cur.lastrowid}


@app.get("/api/user/requests")
async def user_get_requests(request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        raise HTTPException(status_code=401, detail="Unauthorized")

    user_id = session_data.get("user_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT r.request_id, r.status, r.created_at, g.full_name, g.email, g.phone
                   FROM guardian_requests r
                   JOIN guardians g ON r.guardian_id = g.id
                   WHERE r.user_id = %s AND r.status = 'pending'""",
                (user_id,),
            )
            rows = await cur.fetchall()
            requests = []
            for r in rows:
                requests.append({
                    "request_id": r[0],
                    "status": r[1],
                    "created_at": r[2].isoformat() if r[2] else None,
                    "guardian_name": r[3],
                    "email": r[4],
                    "phone": r[5],
                })
            return requests


@app.get("/api/user/connected_guardians")
async def user_get_connected_guardians(request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        raise HTTPException(status_code=401, detail="Unauthorized")

    user_id = session_data.get("user_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT m.mapping_id, m.created_at, g.full_name, g.email, g.phone
                   FROM guardian_user_mapping m
                   JOIN guardians g ON m.guardian_id = g.id
                   WHERE m.user_id = %s""",
                (user_id,),
            )
            rows = await cur.fetchall()
            guardians = []
            for r in rows:
                guardians.append({
                    "mapping_id": r[0],
                    "created_at": r[1].isoformat() if r[1] else None,
                    "guardian_name": r[2],
                    "email": r[3],
                    "phone": r[4],
                })
            return guardians


class RequestActionPayload(BaseModel):
    request_id: int


@app.post("/api/user/accept_request")
async def user_accept_request(payload: RequestActionPayload, request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        raise HTTPException(status_code=401, detail="Unauthorized")

    user_id = session_data.get("user_id")
    request_id = payload.request_id

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT guardian_id, user_id, status FROM guardian_requests WHERE request_id = %s",
                (request_id,),
            )
            req = await cur.fetchone()
            if not req:
                raise HTTPException(status_code=404, detail="Request not found")

            req_guardian_id, req_user_id, req_status = req[0], req[1], req[2]
            if req_user_id != user_id:
                raise HTTPException(status_code=403, detail="Forbidden: This request is not for you")

            if req_status != "pending":
                return {"success": False, "message": f"Request already {req_status}"}

            await cur.execute(
                "UPDATE guardian_requests SET status = 'accepted' WHERE request_id = %s",
                (request_id,),
            )

            try:
                await cur.execute(
                    "INSERT IGNORE INTO guardian_user_mapping (guardian_id, user_id) VALUES (%s, %s)",
                    (req_guardian_id, user_id),
                )
            except Exception as e:
                logger.error(f"Error mapping guardian: {e}")

            return {"success": True, "message": "Request accepted and connected"}


@app.post("/api/user/reject_request")
async def user_reject_request(payload: RequestActionPayload, request: Request):
    token = request.cookies.get("session_token")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "user":
        raise HTTPException(status_code=401, detail="Unauthorized")

    user_id = session_data.get("user_id")
    request_id = payload.request_id

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT user_id, status FROM guardian_requests WHERE request_id = %s",
                (request_id,),
            )
            req = await cur.fetchone()
            if not req:
                raise HTTPException(status_code=404, detail="Request not found")

            req_user_id, req_status = req[0], req[1]
            if req_user_id != user_id:
                raise HTTPException(status_code=403, detail="Forbidden")
            if req_status == "rejected":
                return {"success": True, "message": "Request already rejected"}

            await cur.execute(
                "UPDATE guardian_requests SET status = 'rejected' WHERE request_id = %s",
                (request_id,),
            )

            # Clean up mapping if it exists
            await cur.execute(
                "DELETE FROM guardian_user_mapping WHERE guardian_id = (SELECT guardian_id FROM guardian_requests WHERE request_id = %s) AND user_id = %s",
                (request_id, user_id),
            )

            return {"success": True, "message": "Request rejected"}


@app.get("/api/guardian/user_data")
async def guardian_get_user_data(user_id: str, request: Request, device_id: str = ""):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")

    guardian_id = session_data.get("account_id")

    if not device_id:
        raise HTTPException(status_code=400, detail="device_id is required")

    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = %s AND user_id = %s",
                (guardian_id, user_id),
            )
            mapping = await cur.fetchone()
            if not mapping:
                raise HTTPException(status_code=403, detail="Access denied. You are not connected to this user.")

            await cur.execute(
                "SELECT username FROM users WHERE user_id = %s", (user_id,)
            )
            user_row = await cur.fetchone()
            username = user_row[0] if user_row else "Unknown"

    data = device_eeg_data.get(device_id)
    dev_ts = device_timestamps.get(device_id, 0)
    connected = (time.time() - dev_ts) < 5
    if data:
        return {
            "username": username,
            "user_id": user_id,
            "eeg_data": {**data, "connected": connected},
        }

    return {
        "username": username,
        "user_id": user_id,
        "eeg_data": {"connected": False, "samples": [], "features": {}, "emotion": "unknown", "confidence": 0, "quality": {"quality": "bad", "std": 0, "clipping": 0, "noise_50hz": 0, "issues": [], "score": 0}, "history": []},
    }

# ── Guardian Alert API Endpoints ──────────────────────────────

class PushSubscriptionPayload(BaseModel):
    endpoint: str
    p256dh: str
    auth_key: str

@app.get("/api/guardian/alerts")
async def guardian_get_alerts(request: Request, limit: int = 20, offset: int = 0, unread_only: bool = False):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")
    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")
    limit = min(max(limit, 1), 50)
    offset = max(offset, 0)
    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            where_clause = "WHERE ga.guardian_id = %s"
            params = [guardian_id]
            if unread_only:
                where_clause += " AND ga.is_read = FALSE"
            await cur.execute(f"SELECT COUNT(*) FROM guardian_alerts ga {where_clause}", params)
            total = (await cur.fetchone())[0]
            await cur.execute(
                f"""SELECT ga.alert_id, ga.user_id, ga.device_id, ga.alert_type,
                           ga.emotion, ga.confidence, ga.message, ga.is_read,
                           ga.created_at, u.username
                    FROM guardian_alerts ga
                    LEFT JOIN users u ON ga.user_id = u.user_id
                    {where_clause}
                    ORDER BY ga.created_at DESC
                    LIMIT %s OFFSET %s""",
                (*params, limit, offset),
            )
            rows = await cur.fetchall()
    alerts = []
    for r in rows:
        alerts.append({
            "alert_id": r[0],
            "user_id": r[1],
            "device_id": r[2],
            "alert_type": r[3],
            "emotion": r[4],
            "confidence": float(r[5]) if r[5] else 0,
            "message": r[6],
            "is_read": bool(r[7]),
            "created_at": r[8].isoformat() if r[8] else None,
            "username": r[9] or "Unknown",
        })
    return {"alerts": alerts, "total": total, "limit": limit, "offset": offset}

@app.get("/api/guardian/alerts/unread-count")
async def guardian_alert_unread_count(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")
    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        return {"unread_count": 0}
    try:
        async with mysql_pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT COUNT(*) FROM guardian_alerts WHERE guardian_id = %s AND is_read = FALSE",
                    (guardian_id,),
                )
                count = (await cur.fetchone())[0]
        return {"unread_count": count}
    except Exception as e:
        logger.error(f"Unread count error: {e}")
        return {"unread_count": 0}

@app.post("/api/guardian/alerts/{alert_id}/read")
async def guardian_mark_alert_read(alert_id: int, request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")
    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")
    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE guardian_alerts SET is_read = TRUE WHERE alert_id = %s AND guardian_id = %s",
                (alert_id, guardian_id),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Alert not found")
    return {"success": True}

@app.post("/api/guardian/alerts/read-all")
async def guardian_mark_all_alerts_read(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")
    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")
    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE guardian_alerts SET is_read = TRUE WHERE guardian_id = %s AND is_read = FALSE",
                (guardian_id,),
            )
            updated = cur.rowcount
    return {"success": True, "updated_count": updated}

@app.post("/api/guardian/push/subscribe")
async def guardian_push_subscribe(payload: PushSubscriptionPayload, request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")
    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")
    if not payload.endpoint or not payload.p256dh or not payload.auth_key:
        raise HTTPException(status_code=400, detail="Missing push subscription fields")
    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """INSERT INTO push_subscriptions (guardian_id, endpoint, p256dh, auth_key)
                   VALUES (%s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE p256dh = VALUES(p256dh), auth_key = VALUES(auth_key)""",
                (guardian_id, payload.endpoint, payload.p256dh, payload.auth_key),
            )
    logger.info(f"Push subscription saved for guardian {guardian_id}")
    return {"success": True}

@app.post("/api/guardian/push/unsubscribe")
async def guardian_push_unsubscribe(request: Request):
    token = request.cookies.get("session_token_guardian")
    session_data = get_session_data(token)
    if not session_data or session_data.get("account_type") != "guardian":
        raise HTTPException(status_code=401, detail="Unauthorized")
    guardian_id = session_data.get("account_id")
    if not mysql_pool:
        raise HTTPException(status_code=500, detail="Database not available")
    try:
        body = await request.json()
        endpoint = body.get("endpoint", "")
    except Exception:
        endpoint = ""
    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            if endpoint:
                await cur.execute(
                    "DELETE FROM push_subscriptions WHERE guardian_id = %s AND endpoint = %s",
                    (guardian_id, endpoint),
                )
            else:
                await cur.execute(
                    "DELETE FROM push_subscriptions WHERE guardian_id = %s",
                    (guardian_id,),
                )
    return {"success": True}

@app.get("/api/guardian/push/vapid-public-key")
async def guardian_push_vapid_key():
    if not VAPID_PRIVATE_KEY:
        return {"public_key": ""}
    try:
        from py_vapid import Vapid
        v = Vapid()
        v.private_key = VAPID_PRIVATE_KEY
        return {"public_key": v.public_key}
    except Exception:
        return {"public_key": ""}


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


# ── Device Management Endpoints ────────────────────────────────────
@app.post("/api/device/register")
async def device_register(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    session_data = get_session_data(token)
    user_id = session_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="No user_id in session")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    device_id = body.get("device_id", "").strip().upper()
    device_name = body.get("device_name", "My EEG Device").strip()

    if not device_id or len(device_id) < 3:
        raise HTTPException(status_code=400, detail="Invalid device ID")
    if not device_name or len(device_name) > 100:
        raise HTTPException(status_code=400, detail="Device name must be 1-100 characters")
    if not mysql_pool:
        raise HTTPException(status_code=503, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            try:
                await cur.execute("SELECT user_id FROM devices WHERE device_id = %s", (device_id,))
                existing = await cur.fetchone()
                if existing:
                    raise HTTPException(status_code=409, detail="Device is already registered to another user")

                await cur.execute(
                    "INSERT INTO devices (device_id, user_id, device_name) VALUES (%s, %s, %s)",
                    (device_id, user_id, device_name)
                )
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Device register error: {e}")
                raise HTTPException(status_code=500, detail="Database error. Make sure the devices table exists. Run init_db.sql.")

    logger.info(f"Device registered: {device_id} -> {user_id}")
    return {"success": True, "device_id": device_id, "device_name": device_name}


@app.get("/api/device/list")
async def device_list(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    session_data = get_session_data(token)
    user_id = session_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="No user_id in session")
    if not mysql_pool:
        raise HTTPException(status_code=503, detail="Database not available")

    try:
        async with mysql_pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT device_id, device_name, is_online, last_seen, created_at FROM devices WHERE user_id = %s ORDER BY created_at DESC",
                    (user_id,)
                )
                rows = await cur.fetchall()
    except Exception as e:
        logger.error(f"Device list error: {e}")
        return {"devices": []}

    devices = []
    for row in rows:
        dev_id = row[0]
        last_seen_ts = row[3]
        is_online = False
        if last_seen_ts:
            try:
                seen_dt = last_seen_ts if isinstance(last_seen_ts, datetime) else datetime.fromisoformat(str(last_seen_ts))
                is_online = (datetime.now() - seen_dt).total_seconds() < 5
            except Exception:
                is_online = False

        devices.append({
            "device_id": dev_id,
            "device_name": row[1],
            "is_online": is_online,
            "last_seen": row[3].isoformat() if row[3] else None,
            "created_at": row[4].isoformat() if row[4] else None,
        })

    return {"devices": devices}


@app.post("/api/device/rename")
async def device_rename(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    session_data = get_session_data(token)
    user_id = session_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="No user_id in session")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    device_id = body.get("device_id", "").strip()
    new_name = body.get("new_name", "").strip()

    if not device_id or not new_name:
        raise HTTPException(status_code=400, detail="device_id and new_name required")
    if not mysql_pool:
        raise HTTPException(status_code=503, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE devices SET device_name = %s WHERE device_id = %s AND user_id = %s",
                (new_name, device_id, user_id)
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Device not found")

    return {"success": True, "device_id": device_id, "device_name": new_name}


@app.post("/api/device/unbind")
async def device_unbind(request: Request):
    token = request.cookies.get("session_token")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")
    session_data = get_session_data(token)
    user_id = session_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="No user_id in session")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request body")

    device_id = body.get("device_id", "").strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id required")
    if not mysql_pool:
        raise HTTPException(status_code=503, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM devices WHERE device_id = %s AND user_id = %s",
                (device_id, user_id)
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Device not found")

    device_eeg_data.pop(device_id, None)
    device_timestamps.pop(device_id, None)
    device_negative_consecutive.pop(device_id, None)
    logger.info(f"Device unbound: {device_id} from {user_id}")
    return {"success": True}


# ── EEG Data Endpoints ────────────────────────────────────────────
class EEGPayload(BaseModel):
    device_id: str = Field(..., min_length=3, max_length=50)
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
    if not mysql_pool:
        raise HTTPException(status_code=503, detail="Database not available")

    async with mysql_pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT device_id, user_id, device_name FROM devices WHERE device_id = %s",
                (payload.device_id,)
            )
            device_row = await cur.fetchone()

    if not device_row:
        raise HTTPException(status_code=403, detail="Device not registered")

    device_owner = device_row[1]

    async with _state_lock:
        global latest_data_timestamp
        latest_data_timestamp = time.time()
        device_timestamps[payload.device_id] = time.time()

    if mysql_pool:
        try:
            async with mysql_pool.acquire() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "UPDATE devices SET is_online = TRUE, last_seen = NOW() WHERE device_id = %s",
                        (payload.device_id,),
                    )
                await conn.commit()
        except Exception as e:
            logger.warning(f"Failed to update device status: {e}")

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

        prev_cal = latest_data.get("calibration_samples", {lbl: 0 for lbl in VALID_LABELS})
        latest_data.clear()
        latest_data.update({
            "samples": payload.samples,
            "features": features,
            "emotion": emotion,
            "confidence": confidence,
            "quality": quality,
            "label": current_label,
            "calibration_samples": prev_cal,
            "history": recent_history,
        })

        device_eeg_data[payload.device_id] = {
            "samples": payload.samples,
            "features": features,
            "emotion": emotion,
            "confidence": confidence,
            "quality": quality,
            "label": current_label,
            "calibration_samples": prev_cal,
            "history": list(recent_history),
            "device_id": payload.device_id,
            "device_name": device_row[2],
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

    # Trigger guardian alerts
    if device_owner and emotion != "unknown" and quality.get("quality") != "bad":
        asyncio.create_task(
            process_guardian_alerts(payload.device_id, device_owner, emotion, confidence)
        )

    return latest_data


@app.get("/latest")
async def get_latest(request: Request, device_id: Optional[str] = None):
    token = request.cookies.get("session_token") or request.cookies.get("session_token_guardian")
    if not is_authenticated(token):
        raise HTTPException(status_code=401, detail="Not authenticated")

    if device_id:
        dev_data = device_eeg_data.get(device_id)
        dev_ts = device_timestamps.get(device_id, 0)
        connected = (time.time() - dev_ts) < 5
        if dev_data:
            return {**dev_data, "connected": connected}
        return {"connected": False, "samples": [], "features": {}, "emotion": "unknown", "confidence": 0, "quality": {"quality": "bad", "std": 0, "clipping": 0, "noise_50hz": 0, "issues": [], "score": 0}, "history": []}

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

    sample_counts = _read_csv_sample_counts()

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

    sample_counts = _read_csv_sample_counts()

    total = sum(v for k, v in sample_counts.items() if k != "unknown")
    if total < 50:
        return {"success": False, "error": f"Not enough data. Found {total} samples, need at least 50."}

    logger.info(f"Training started — {total} samples")
    if _training_lock.locked():
        return {"success": False, "error": "Training already in progress. Please wait."}
    try:
        async with _training_lock:
            import train
            async with _csv_lock:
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

    client_ip = get_client_ip(request)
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
    assistant_provider = body.get("provider", "groq")
    if assistant_provider not in ("ollama", "groq"):
        assistant_provider = "groq"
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
