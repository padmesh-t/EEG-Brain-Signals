# NeuroSense EEG — Brain-Computer Interface

Real-time EEG emotion detection and brain-based authentication using BioAmp EXG Pill and ESP32.

## Features

- **Live EEG Waveform** — Real-time visualization at 256Hz
- **Emotion Recognition** — Detects Relaxed, Focused, Positive, Negative states
- **Brain Authentication** — Biometric login using EEG brainwave signatures
- **Master Key Bypass** — Fallback authentication with configurable key
- **Web Calibration** — Tiered calibration system with progressive unlock
- **Signal Quality Monitoring** — Real-time quality scoring with issue detection

## Project Structure

```
Neurology/
├── server.py              # FastAPI backend (auth, EEG processing, ML inference)
├── dashboard.html         # Live EEG visualization dashboard
├── auth.html              # Login page (brain auth + master key)
├── calibrate.html         # Web-based calibration interface
├── train.py               # ML model training pipeline
├── record_baseline.py     # CLI for recording auth baselines
├── requirements.txt       # Python dependencies
├── .gitignore             # Git ignore rules
│
├── brain-auth/            # Brain authentication data
│   └── baseline.json      # Stored biometric signature
│
├── data/                  # Collected EEG data
│   └── personal_eeg_data.csv
│
├── models/                # Trained ML models
│   ├── emotion_model.pkl
│   ├── label_encoder.pkl
│   └── model_metadata.json
│
├── firmware/              # ESP32 firmware
│   ├── NeuroSense_EEG/    # Main firmware (WiFi + server)
│   ├── HardwareTest/      # Hardware test sketch
│   └── README.md          # Firmware setup guide
│
└── reports/               # Code review reports
    └── CODE_REVIEW_REPORT.md
```

## Quick Start

### 1. Install Dependencies

```bash
cd D:\AI-Project\Neurology
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Create a `.env` file or set environment variables:

```bash
# Required for production (master key auth)
set NEUROSENSE_MASTER_KEY=your-secret-key

# Optional: API key for ESP32 data endpoint
set NEUROSENSE_API_KEY=your-api-key

# Optional: CORS origins (default: http://localhost:8000)
set CORS_ORIGINS=http://localhost:8000

# Optional: Session timeout in hours (default: 1)
set SESSION_TTL_HOURS=1
```

### 3. Test Hardware

Upload `firmware/HardwareTest/HardwareTest.ino` to ESP32. Open Serial Plotter at 115200 baud to verify EEG signal.

### 4. Upload Main Firmware

1. Edit `firmware/NeuroSense_EEG/NeuroSense_EEG.ino`:
   - Set `WIFI_SSID` and `WIFI_PASS`
   - Set `SERVER_URL` to your PC's IP (e.g., `http://192.168.1.100:8000/data`)
2. Upload to ESP32

### 5. Start Server

```bash
python -m uvicorn server:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` in browser. You'll be redirected to the login page.

### 6. Authenticate

- **Brain Auth**: Click "Start Brain Authentication" (requires ESP32 connected)
- **Master Key**: Enter the master key configured in `NEUROSENSE_MASTER_KEY`

### 7. Calibrate

1. Login to the dashboard
2. Click "Calibrate" to open the calibration page
3. Record samples for each mode (Relaxed, Focused, etc.)
4. Higher-tier modes unlock as you collect 50+ samples per core mode

### 8. Train Model

```bash
python train.py
```

Restart the server after training. Predictions will appear on the dashboard.

## API Endpoints

### Authentication

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/auth/start` | Start brain auth collection |
| POST | `/auth/verify` | Verify brain auth + create session |
| POST | `/auth/master-key` | Authenticate with master key |
| GET | `/auth/status` | Check if session is valid |
| POST | `/auth/logout` | Destroy session |
| POST | `/auth/baseline/start` | Start baseline recording |
| POST | `/auth/baseline/stop` | Save baseline to file |

### EEG Data

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| POST | `/data` | Receive EEG from ESP32 | API Key |
| GET | `/latest` | Get latest EEG data + predictions | None |
| POST | `/set_label/{emotion}` | Set calibration label | None |
| GET | `/status` | Get calibration status + sample counts | None |
| GET | `/health` | Health check (model, sessions, uptime) | None |

### Pages

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Redirect to dashboard or login |
| GET | `/login` | Login page |
| GET | `/dashboard` | EEG dashboard (auth required) |
| GET | `/calibrate` | Calibration page (auth required) |

## Hardware Setup

### Components

| Component | Purpose |
|-----------|---------|
| ESP32 Dev Board | Microcontroller + WiFi |
| BioAmp EXG Pill | EEG analog front-end |
| Gel electrodes | Fp1, Fp2, REF (earlobe) |
| Jumper wires | Connections |

### Wiring

```
BioAmp EXG Pill          ESP32
──────────────           ──────
VCC          ──────────── 3.3V
GND          ──────────── GND
OUT          ──────────── GPIO 34
REF          ──────────── Right earlobe
IN+          ──────────── Fp1 (left forehead)
IN-          ──────────── Fp2 (right forehead)
```

### Electrode Placement (10-20 System)

- **IN+** → Fp1 (left forehead, above eyebrow)
- **IN-** → Fp2 (right forehead, above eyebrow)
- **REF** → Right earlobe (bony part behind ear)
- **GND** → Left earlobe (optional, improves signal)

## Emotion Detection

| State | EEG Pattern | Brain Region |
|-------|-------------|--------------|
| Relaxed | High alpha, low beta | Prefrontal cortex |
| Focused | High beta, low alpha | Prefrontal cortex |
| Positive | Balanced alpha-beta | Prefrontal cortex |
| Negative | High theta, high beta | Prefrontal cortex |

### Features Extracted

| Feature | Range | Description |
|---------|-------|-------------|
| Delta | 0.5-4 Hz | Deep sleep |
| Theta | 4-8 Hz | Drowsiness, creativity |
| Alpha | 8-13 Hz | Relaxation, calm |
| Beta | 13-30 Hz | Focus, active thinking |
| Gamma | 30-45 Hz | Higher cognition |
| Variance | 0+ | Signal variability |
| Signal Quality | 0-100 | Quality score |

## Expected Accuracy

| Data Amount | Expected Accuracy |
|-------------|-------------------|
| + 1 calibration (10 min) | ~60-70% |
| + 4 calibrations (40 min) | ~70-80% |
| + 10 calibrations (100 min) | ~80-85% |

## Security

- **Session cookies** are `HttpOnly` and `SameSite=strict`
- **Master key** is read from environment variable (not hardcoded)
- **API key** required for `/data` endpoint (configurable)
- **Rate limiting** on master key endpoint (5 attempts/60s)
- **Session TTL** defaults to 1 hour (configurable)
- **CORS** restricted to configured origins
- **Input validation** on EEG samples (0-4095, max 1024 per batch)

See `reports/CODE_REVIEW_REPORT.md` for full security audit.

## Tips for Better Results

1. **Consistent placement**: Always place electrodes in the same positions
2. **Skin prep**: Use Nuprep gel, wipe with alcohol swab
3. **Quiet room**: Minimize electrical interference
4. **Stay still**: Avoid jaw clenching, eye blinking, head movement
5. **More data**: Run calibration 3-4 times before training
6. **Rest between sessions**: Take 30-second breaks between states
