# NeuroSense EEG

Brain-computer interface with real-time emotion recognition, MySQL authentication, AI wellness assistant, guardian monitoring, and device management system.

## Features

- **Live EEG Processing** — Real-time band power extraction (alpha, beta, theta, delta, gamma)
- **Emotion Recognition** — ML-powered classification (Relaxed, Focused, Positive, Negative, Calm, Stressed)
- **Web Calibration** — Tiered recording modes with quality feedback
- **MySQL Authentication** — Secure signup/login with bcrypt password hashing
- **Device Management** — Register ESP32 devices by serial ID, multiple devices per user
- **Guardian System** — Elderly care monitoring with live EEG viewing by guardians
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
├── server.py              # FastAPI backend — auth, EEG, ML, assistant, guardian
├── train.py               # ML training pipeline
├── auth.html              # Login/signup page
├── dashboard.html         # Live EEG dashboard with voice assistant
├── calibrate.html         # Web-based calibration with tiered modes
├── guardian_auth.html     # Guardian login/register page
├── guardian_dashboard.html # Guardian monitoring dashboard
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
| POST | `/auth/signup` | No | Create user account |
| POST | `/auth/login` | No | Login |
| POST | `/auth/logout` | Yes | Logout |
| GET | `/auth/status` | No | Check auth state (?role=user\|guardian) |
| GET | `/auth/me` | Yes | Get current user info (?role=user\|guardian) |
| POST | `/auth/guardian/signup` | No | Create guardian account |
| POST | `/auth/guardian/login` | No | Guardian login |

### Guardian Connection
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/api/guardian/search_user` | Guardian | Search user by ID/username |
| GET | `/api/guardian/connected_users` | Guardian | List connected users |
| POST | `/api/guardian/send_request` | Guardian | Send connection request |
| GET | `/api/guardian/user_data` | Guardian | Get user's live EEG data |
| GET | `/api/user/requests` | User | List pending guardian requests |
| GET | `/api/user/connected_guardians` | User | List connected guardians |
| POST | `/api/user/accept_request` | User | Accept guardian request |
| POST | `/api/user/reject_request` | User | Reject guardian request |

### EEG Data
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/data` | Device | Submit EEG samples (device_id required) |
| GET | `/latest` | Yes | Get latest prediction (?device_id=X) |
| POST | `/set_label/{emotion}` | Yes | Set calibration label |
| GET | `/status` | Yes | Get sample counts |

### Device Management
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/api/device/register` | User | Bind device to account |
| GET | `/api/device/list` | User | List user's devices |
| POST | `/api/device/rename` | User | Rename a device |
| POST | `/api/device/unbind` | User | Unbind device from account |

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
