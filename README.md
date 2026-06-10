# NeuroSense EEG Emotion Detection System

Real-time emotion detection using EEG brainwave analysis with BioAmp EXG Pill and ESP32.

## Project Structure

```
Neurology/
├── server.py              # FastAPI server (receives EEG, runs ML, serves dashboard)
├── train.py               # ML model training (Random Forest vs Gradient Boosting)
├── calibrate.py           # Guided calibration with state prompts
├── synthetic_data.py      # Synthetic EEG data generator
├── dashboard.html         # Real-time visualization dashboard
├── noise_check.py         # Serial raw signal monitor
├── requirements.txt       # Python dependencies
├── data/                  # Collected personal EEG data
├── models/                # Trained ML models
└── firmware/              # ESP32 Arduino sketches
    ├── NeuroSense_EEG/    # Main firmware (WiFi + server connection)
    ├── HardwareTest/      # Test sketch (Serial Plotter only)
    └── README.md          # Firmware setup instructions
```

## Quick Start

### 1. Install Python Dependencies

```bash
cd D:\AI-Project\Neurology
pip install -r requirements.txt
```

### 2. Test Hardware

Upload `firmware/HardwareTest/HardwareTest.ino` to ESP32, open Serial Plotter at 115200 baud to verify EEG signal.

### 3. Upload Main Firmware

1. Edit `firmware/NeuroSense_EEG/NeuroSense_EEG.ino`:
   - Set `WIFI_SSID` and `WIFI_PASS`
   - Set `SERVER_URL` to your PC's IP (e.g., `http://192.168.1.100:8000/data`)
2. Upload to ESP32

### 4. Start Server

```bash
python server.py
```

Open `http://localhost:8000` in browser.

### 5. Calibrate

```bash
python calibrate.py
```

Follow the on-screen prompts (4 states x 2 minutes each ≈ 10 minutes).

### 6. Train Model

```bash
python train.py
```

Restart the server after training. Predictions will appear on the dashboard.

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

The system detects 4 emotional states:

| State | EEG Pattern | Brain Region |
|-------|-------------|--------------|
| Relaxed | High alpha, low beta | Prefrontal cortex |
| Focused | High beta, low alpha | Prefrontal cortex |
| Positive | Balanced alpha-beta | Prefrontal cortex |
| Negative | High theta, high beta | Prefrontal cortex |

### Features Extracted (7 total)

- **Delta** (0.5-4 Hz): Deep sleep
- **Theta** (4-8 Hz): Drowsiness, creativity
- **Alpha** (8-13 Hz): Relaxation, calm
- **Beta** (13-30 Hz): Focus, active thinking
- **Gamma** (30-45 Hz): Higher cognition
- **Variance**: Signal variability
- **Signal Quality**: Quality score (0-100)

## Expected Accuracy

| Data Amount | Expected Accuracy |
|-------------|-------------------|
| Synthetic only | ~45-55% |
| + 1 calibration (10 min) | ~60-70% |
| + 4 calibrations (40 min) | ~70-80% |
| + 10 calibrations (100 min) | ~80-85% |

## Tips for Better Results

1. **Consistent placement**: Always place electrodes in the same positions
2. **Skin prep**: Use Nuprep gel, wipe with alcohol swab
3. **Quiet room**: Minimize electrical interference
4. **Stay still**: Avoid jaw clenching, eye blinking, head movement
5. **More data**: Run calibration 3-4 times before training
6. **Rest between sessions**: Take 30-second breaks between states
