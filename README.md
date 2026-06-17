# NeuroSense EEG

Brain-computer interface with real-time emotion recognition, MySQL authentication, and AI wellness assistant.

## Features

- **Live EEG Processing** — Real-time band power extraction (alpha, beta, theta, delta, gamma)
- **Emotion Recognition** — ML-powered classification (Relaxed, Focused, Positive, Negative, Calm, Stressed)
- **Web Calibration** — Tiered recording modes with quality feedback
- **MySQL Authentication** — Secure signup/login with bcrypt password hashing
- **Voice Assistant** — Ollama (local) or Groq (cloud) LLM with TTS support
- **Security** — Rate limiting, CORS, secure cookies, security headers

## Quick Start

### Prerequisites

- Python 3.14+
- XAMPP (MySQL on port 3306)
- Ollama (optional, for local LLM)

### Setup

```bash
# 1. Create database
# Run init_db.sql in phpMyAdmin or MySQL CLI

# 2. Create virtual environment
python -m venv venv
venv\Scripts\activate  # Windows
pip install -r requirements.txt

# 3. Configure environment
copy .env.example .env
# Edit .env with your settings

# 4. Run server
python server.py
```

Open http://localhost:8000 in your browser.

## Project Structure

```
Neurology/
├── server.py              # FastAPI backend — auth, EEG, ML, assistant
├── train.py               # ML training pipeline
├── auth.html              # Login/signup page
├── dashboard.html         # Live EEG dashboard with voice assistant
├── calibrate.html         # Web-based calibration with tiered modes
├── requirements.txt       # Python dependencies
├── init_db.sql            # MySQL schema + user creation
├── .env.example           # Environment variable template
├── .gitignore
├── data/                  # EEG calibration data (CSV)
├── models/                # Trained ML models (PKL)
├── firmware/              # ESP32 EEG firmware
└── reports/               # Code review reports
```

## API Endpoints

### Authentication
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/auth/signup` | No | Create account |
| POST | `/auth/login` | No | Login |
| POST | `/auth/logout` | Yes | Logout |
| GET | `/auth/status` | No | Check auth state |

### EEG Data
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/data` | Yes | Submit EEG samples |
| GET | `/latest` | Yes | Get latest prediction |
| POST | `/set_label/{emotion}` | Yes | Set calibration label |
| GET | `/status` | Yes | Get sample counts |

### Training
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/train` | Yes | Train ML model |

### Voice Assistant
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/assistant/chat` | Yes | Chat with assistant |
| GET | `/assistant/settings` | Yes | Get provider |
| POST | `/assistant/settings` | Yes | Set provider |
| POST | `/assistant/tts` | Yes | Text-to-speech |

### System
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/health` | No | Readiness probe |
| GET | `/healthz` | No | Liveness probe |
| GET | `/model/info` | No | Model metadata |
| GET | `/admin/config` | Yes | Server configuration |

## Configuration

Environment variables (set in `.env`):

| Variable | Default | Description |
|----------|---------|-------------|
| `MYSQL_HOST` | localhost | MySQL host |
| `MYSQL_PORT` | 3306 | MySQL port |
| `MYSQL_USER` | neurosense | MySQL user |
| `MYSQL_PASSWORD` | neurosense_password | MySQL password |
| `MYSQL_DATABASE` | neurosense | Database name |
| `SESSION_TTL_HOURS` | 1 | Session expiry |
| `CORS_ORIGINS` | http://localhost:8000 | Allowed origins |
| `COOKIE_SECURE` | false | Secure cookies (HTTPS) |
| `LOG_LEVEL` | INFO | Logging level |
| `RATE_LIMIT_WINDOW` | 60 | Rate limit window (sec) |
| `RATE_LIMIT_MAX` | 5 | Max requests per window |
| `SERVER_HOST` | 127.0.0.1 | Bind address |
| `SERVER_PORT` | 8000 | Server port |
| `OLLAMA_HOST` | http://localhost:11434 | Ollama URL |
| `GROQ_API_KEY` | (empty) | Groq API key |

## Security

- Session cookies: `HttpOnly`, `SameSite=Strict`, optional `Secure`
- Rate limiting on auth and assistant endpoints
- Security headers: `X-Content-Type-Options`, `X-Frame-Options`, `X-XSS-Protection`
- bcrypt password hashing with per-request salting
- Model file permission checks before loading
- Input sanitization on assistant context
- Global exception handler (no stack trace leaks)

## License

MIT
