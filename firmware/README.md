# NeuroSense EEG Firmware

Arduino sketches for ESP32 + BioAmp EXG Pill EEG recording.

## Files

| File | Purpose |
|------|---------|
| `NeuroSense_EEG/NeuroSense_EEG.ino` | Main sketch — reads EEG, sends to server via WiFi |
| `HardwareTest/HardwareTest.ino` | Test sketch — verify hardware connection via Serial Plotter |

## Setup Instructions

### Prerequisites

1. Install [Arduino IDE](https://www.arduino.cc/en/software) (v2.0+)
2. Install ESP32 board package:
   - Open Arduino IDE → File → Preferences
   - Add to "Additional Board Manager URLs":
     ```
     https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
     ```
   - Tools → Board → Boards Manager → Search "esp32" → Install

### Hardware Test (Do this first!)

1. Connect BioAmp EXG Pill to ESP32:
   ```
   BioAmp OUT  → ESP32 GPIO 34
   BioAmp VCC  → ESP32 3.3V
   BioAmp GND  → ESP32 GND
   ```

2. Place electrodes:
   - IN+  → Fp1 (left forehead, above eyebrow)
   - IN-  → Fp2 (right forehead, above eyebrow)
   - REF  → Right earlobe (bony part behind ear)
   - GND  → Left earlobe (optional, for better signal)

3. Upload `HardwareTest/HardwareTest.ino`:
   - Tools → Board → ESP32 Arduino → ESP32 Dev Module
   - Tools → Port → Select your ESP32's COM port
   - Upload

4. Open Serial Plotter:
   - Tools → Serial Plotter
   - Set baud rate to 115200
   - You should see a wavy EEG signal (0-4095 range)
   - Wait 5 seconds for the signal to stabilize

### Main Sketch (NeuroSense EEG)

1. Open `NeuroSense_EEG/NeuroSense_EEG.ino`

2. Edit configuration at the top:
   ```cpp
   const char* WIFI_SSID = "YOUR_WIFI_SSID";
   const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
   const char* SERVER_URL = "http://192.168.1.100:8000/data";
   ```

3. Find your PC's IP address:
   - Windows: Open Command Prompt, type `ipconfig`
   - Look for "IPv4 Address" (e.g., 192.168.1.100)

4. Upload the sketch to ESP32

5. Start the Python server:
   ```bash
   cd D:\AI-Project\Neurology
   python server.py
   ```

6. Open dashboard in browser:
   ```
   http://localhost:8000
   ```

## Wiring Diagram

```
┌─────────────────┐         ┌─────────────────┐
│  BioAmp EXG Pill│         │     ESP32       │
│                 │         │                 │
│  VCC  ─────────┼─────────┼── 3.3V          │
│  GND  ─────────┼─────────┼── GND           │
│  OUT  ─────────┼─────────┼── GPIO 34       │
│  REF  ─────────┼─────────┼── Earlobe elect.│
│  IN+  ─────────┼─────────┼── Fp1 electrode │
│  IN-  ─────────┼─────────┼── Fp2 electrode │
└─────────────────┘         └─────────────────┘
```

## Troubleshooting

| Problem | Solution |
|---------|----------|
| No signal / flat line | Check electrode placement, apply Nuprep gel |
| High 50Hz noise | Move away from power cables, ensure good electrode contact |
| WiFi connection fails | Check SSID/password, ensure ESP32 is in range |
| HTTP errors | Verify server is running, check IP address |
| Signal clips (0 or 4095) | Electrodes may be touching, reposition them |

## Signal Quality Tips

1. **Skin preparation**: Rub Nuprep gel on forehead, wipe with alcohol swab
2. **Electrode contact**: Ensure gel electrodes have good adhesion
3. **Reference placement**: Earlobe reference is critical for clean EEG
4. **Minimize movement**: Stay still during recording
5. **Quiet environment**: Reduce electrical interference from nearby devices
