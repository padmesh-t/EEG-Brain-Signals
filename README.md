# NeuroSense EEG — Brain-Computer Interface (React + Node.js)

Real-time EEG emotion detection, guardian remote monitoring, and AI wellness assistant using BioAmp EXG Pill and ESP32.

## Architecture

- **Frontend (`client/`)**: React + Vite + React Router SPA (User Auth, Live EEG Dashboard, Calibration, Guardian Auth, Guardian Control Center).
- **Backend (`server/`)**: Node.js + Express API server handling authentication, MySQL guardian/user links, EEG signal processing (`eegDsp.js`), calibration CSV logging, and Ollama/Groq assistant integration.
- **ML Bridge (`server/mlBridge.js` + `server/ml_worker.py` + `train.py`)**: Persistent Python worker for `.pkl` emotion inference, `train.py` model training, and optional Piper TTS.
- **Hardware (`firmware/`)**: ESP32 Arduino sketch streaming raw 256 Hz EEG ADC batches to `POST /data`.

## Project Structure

```
Neurology/
├── client/                  # React + Vite frontend
│   └── src/
│       ├── components/      # WaveformCanvas, BandPowersCard, EmotionCard, VoiceAssistant, etc.
│       ├── pages/           # UserAuthPage, DashboardPage, CalibratePage, GuardianAuthPage, GuardianDashboardPage
│       └── styles/          # Page-scoped stylesheets
├── server/                  # Node.js Express backend
│   ├── index.js             # Express server & API routes
│   ├── config.js            # Environment config & thresholds
│   ├── db.js                # MySQL connection pool (mysql2)
│   ├── session.js           # Session management & rate limiting
│   ├── eegDsp.js            # Butterworth bandpass, Welch PSD, signal quality check
│   ├── csvStore.js          # Calibration CSV reader/writer
│   ├── mlBridge.js          # Node <-> Python ML worker bridge
│   └── ml_worker.py         # Persistent Python worker for .pkl inference, train.py, Piper TTS
├── train.py                 # ML training pipeline (Random Forest, Gradient Boosting, XGBoost)
├── init_db.sql              # MySQL schema for users, guardians, requests, mappings
├── requirements.txt         # Python ML dependencies
├── package.json             # Root scripts (install:all, dev, build, start)
├── data/                    # Collected EEG CSV data
├── models/                  # Trained .pkl models & metadata
└── firmware/                # ESP32 sketches
```

## Quick Start

### 1. Install Dependencies

```bash
npm run install:all
pip install -r requirements.txt
```

### 2. Configure Database & Environment

Run `init_db.sql` in MySQL (e.g. XAMPP phpMyAdmin), then copy `.env.example` to `.env` and fill in your settings (`MYSQL_*`, `OLLAMA_HOST`, `GROQ_API_KEY`, etc.).

### 3. Build & Run (Production)

```bash
npm run build
npm start
```

Open `http://localhost:8000` in your browser.

### 4. Development Mode (Hot Reload)

```bash
npm run dev
```

- React dev server: `http://localhost:5173` (proxies API requests to port `8000`)
- Node.js API server: `http://localhost:8000` (with `--watch`)

## API Endpoints

- **Auth**: `POST /auth/signup`, `POST /auth/login`, `GET /auth/status`, `GET /auth/me`, `POST /auth/logout`, `POST /auth/guardian/signup`, `POST /auth/guardian/login`
- **Guardian Linking**: `GET /api/guardian/search_user`, `GET /api/guardian/connected_users`, `POST /api/guardian/send_request`, `GET /api/user/requests`, `GET /api/user/connected_guardians`, `POST /api/user/accept_request`, `POST /api/user/reject_request`, `GET /api/guardian/user_data`
- **EEG & ML**: `POST /data`, `GET /latest`, `POST /set_label/:emotion`, `GET /status`, `POST /train`, `GET /health`
- **Assistant**: `POST /assistant/chat`, `GET /assistant/settings`, `POST /assistant/settings`, `POST /assistant/tts`
