# NeuroSense EEG — Project Report

**Date:** 2026-06-17
**Version:** 2.1.0
**Overall Score:** 8.5/10

---

## Executive Summary

NeuroSense is a full-stack brain-computer interface with real-time EEG emotion recognition, MySQL authentication, and an AI wellness voice assistant. The project has undergone comprehensive security hardening, observability improvements, and code quality fixes across 3 review cycles.

**Current State:** Production-ready for local/personal use.

---

## Project Statistics

| Metric | Value |
|--------|-------|
| Total files | 12 |
| Total lines of code | 4,010 |
| API endpoints | 21 |
| JavaScript functions | 27 |
| CSS rules | ~145 |
| Python functions/classes | 22 |
| Security measures | 13 |
| Configuration options | 16 |

---

## Technology Stack

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI 2.1.0 (Python 3.14+) |
| Database | MySQL (XAMPP) via aiomysql |
| Auth | bcrypt + session tokens |
| ML/DSP | NumPy, SciPy, scikit-learn, XGBoost |
| LLM | Ollama (local) + Groq (cloud) |
| TTS | Piper TTS + Web Speech API |
| Frontend | Vanilla HTML/CSS/JS, Canvas API |
| Hardware | ESP32 + BioAmp EXG Pill (256Hz) |

---

## File Inventory

| File | Lines | Purpose |
|------|-------|---------|
| `server.py` | 1,045 | FastAPI backend — auth, EEG, ML, assistant |
| `train.py` | 254 | ML training pipeline (RF, GB, XGBoost) |
| `auth.html` | 436 | Login/signup page |
| `dashboard.html` | 1,596 | Live EEG dashboard + voice assistant |
| `calibrate.html` | 1,129 | Tiered calibration with quality feedback |
| `requirements.txt` | 14 | Python dependencies |
| `.env` | 34 | Environment configuration |
| `.env.example` | 35 | Configuration template |
| `.gitignore` | 47 | Git exclusions |
| `init_db.sql` | 17 | MySQL schema + user creation |
| `README.md` | 135 | Project documentation |
| `workflow.md` | 312 | Data flow walkthrough |

---

## API Endpoints (21)

### Authentication (4)
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/auth/signup` | No | Create account |
| POST | `/auth/login` | No | Login |
| GET | `/auth/status` | No | Check auth state |
| POST | `/auth/logout` | Yes | Logout |

### Pages (4)
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/login` | No | Auth page |
| GET | `/dashboard` | Yes | Dashboard |
| GET | `/calibrate` | Yes | Calibration |
| GET | `/` | No | Root redirect |

### EEG Data (4)
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/data` | Yes | Submit EEG samples |
| GET | `/latest` | Yes | Get latest prediction |
| POST | `/set_label/{emotion}` | Yes | Set calibration label |
| GET | `/status` | Yes | Get sample counts |

### ML (1)
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/train` | Yes | Train model |

### Voice Assistant (4)
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/assistant/chat` | Yes | Chat with assistant |
| GET | `/assistant/settings` | Yes | Get provider |
| POST | `/assistant/settings` | Yes | Set provider |
| POST | `/assistant/tts` | Yes | Text-to-speech |

### System (4)
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/healthz` | No | Liveness probe |
| GET | `/health` | No | Readiness probe |
| GET | `/model/info` | No | Model metadata |
| GET | `/admin/config` | Yes | Server config |

---

## Security Assessment — 8/10

| Measure | Status |
|---------|--------|
| bcrypt password hashing | Implemented |
| Session tokens (TTL, max sessions) | Implemented |
| Rate limiting (per-IP, configurable) | Implemented |
| CORS (configurable origins) | Implemented |
| Security headers (5 headers) | Implemented |
| Input validation (Pydantic, regex) | Implemented |
| SQL injection prevention | Implemented |
| XSS prevention (textContent) | Implemented |
| Model file permission checks | Implemented |
| Global exception handler | Implemented |
| Secure cookies (HttpOnly, SameSite) | Implemented |
| `.env` in `.gitignore` | Implemented |
| Database least-privilege user | Implemented |

---

## Code Quality Assessment — 9/10

| Metric | Assessment |
|--------|------------|
| Code organization | Clean separation of concerns |
| Error handling | Comprehensive try/except with logging |
| Logging | Structured, configurable level |
| Configuration | All tunables via env vars |
| Documentation | README + workflow.md |
| Input validation | Pydantic + regex + range checks |
| Dead code | None found |
| Type hints | Present on key functions |

---

## Configuration Options (16)

| Variable | Default | Description |
|----------|---------|-------------|
| `MYSQL_HOST` | localhost | MySQL host |
| `MYSQL_PORT` | 3306 | MySQL port |
| `MYSQL_USER` | neurosense | MySQL user |
| `MYSQL_PASSWORD` | neurosense_password | MySQL password |
| `MYSQL_DATABASE` | neurosense | Database name |
| `SESSION_TTL_HOURS` | 1 | Session expiry |
| `CORS_ORIGINS` | http://localhost:8000 | Allowed origins |
| `COOKIE_SECURE` | false | Secure cookies |
| `LOG_LEVEL` | INFO | Logging level |
| `RATE_LIMIT_WINDOW` | 60 | Rate limit window |
| `RATE_LIMIT_MAX` | 5 | Max requests/window |
| `RATE_LIMIT_CLEANUP_INTERVAL` | 300 | Cleanup interval |
| `SERVER_HOST` | 127.0.0.1 | Bind address |
| `SERVER_PORT` | 8000 | Server port |
| `OLLAMA_HOST` | http://localhost:11434 | Ollama URL |
| `GROQ_API_KEY` | (empty) | Groq API key |

---

## Features Implemented

1. Real-time EEG processing (256Hz, 5-band extraction)
2. Signal quality analysis (flat, clipping, noise, artifacts)
3. Emotion recognition (RF, GB, XGBoost auto-select)
4. Web calibration (tiered modes, quality feedback)
5. MySQL authentication (bcrypt, sessions, rate limiting)
6. Voice assistant (Ollama/Groq, TTS, voice input)
7. Security (headers, CORS, cookies, permissions)
8. Health monitoring (liveness + readiness probes)

---

## Architecture

```
ESP32 (EEG 256Hz) → HTTP POST /data → FastAPI Server
                                           │
                    ┌───────────────────────┼───────────────────────┐
                    │                       │                       │
              Signal Quality          ML Inference            Auth (MySQL)
              DSP Pipeline         (RF/GB/XGBoost)         bcrypt + sessions
                    │                       │                       │
                    └───────────────────────┼───────────────────────┘
                                           │
                              ┌────────────┼────────────┐
                              │            │            │
                        Dashboard     Calibrate     Voice Assistant
                        (polling)     (recording)   (Ollama/Groq)
```

---

## Change History

| Date | Version | Changes |
|------|---------|---------|
| 2026-06-12 | 1.0 | Initial code review (5/10) |
| 2026-06-17 | 2.0 | MySQL auth, voice assistant, security overhaul |
| 2026-06-17 | 2.1 | Observability, governance, dead code removal |

---

## Remaining Issues (Minor)

| # | Severity | Issue |
|---|----------|-------|
| 1 | Low | In-memory sessions lost on restart (by design) |
| 2 | Low | HTML files are monolithic (acceptable for self-contained) |
| 3 | Info | TTS temp cleanup could fail on Windows (edge case) |

---

*Report generated by NeuroSense code review process.*
