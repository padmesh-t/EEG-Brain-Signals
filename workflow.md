# NeuroSense EEG — Data Flow

Complete walkthrough of how EEG data travels from the brain to the dashboard.

## Overview

```
ESP32 (Hardware)          WiFi HTTP POST           Server (Python)           Dashboard (Browser)
┌─────────────┐          ┌──────────────┐         ┌──────────────────┐       ┌───────────────┐
│ BioAmp EXG  │────ADC───│ analogRead() │────JSON─│ POST /data       │───────│ GET /latest   │
│ Pill (EEG)  │  0-4095  │ GPIO 34      │         │ Signal Quality   │       │ Waveform      │
│             │  256Hz   │ 256 samples  │         │ Feature Extract  │       │ Band Powers   │
│ Fp1 / Fp2   │          │ per batch    │         │ ML Prediction    │       │ Emotion       │
└─────────────┘          └──────────────┘         └──────────────────┘       └───────────────┘
```

---

## Step 1: ESP32 Reads Raw EEG

**File:** `firmware/NeuroSense_EEG/NeuroSense_EEG.ino`

The BioAmp EXG Pill amplifies the brain's electrical signals (microvolts) and outputs an analog voltage (0-3.3V). The ESP32 reads this as a 12-bit ADC value:

```cpp
int rawValue = analogRead(INPUT_PIN);   // GPIO 34
// Returns: 0 to 4095 (12-bit ADC)
// 0 = 0V, 4095 = 3.3V
// EEG signal rides on ~2048 midpoint (1.65V)
```

**Sampling:** 256 Hz (one reading every ~3.9ms). After 256 samples (1 second of data), the batch is sent:

```json
{
  "device_id": "NS-A1B2C3",                   // Device serial ID (printed on product)
  "samples": [1802, 1815, 1798, 1830, ...],   // 256 raw ADC values
  "timestamp": 12345                           // millis() since boot
}
```

---

## Step 2: Server Receives Data

**File:** `server.py` — `POST /data` (receive_eeg)

```python
@app.post("/data")
async def receive_eeg(payload: EEGPayload):
    # payload.device_id = "NS-A1B2C3"
    # payload.samples = [1802, 1815, 1798, ...]  (256 ints)
    # payload.timestamp = 12345
```

The server first validates the device ID against the `devices` table. If not registered, it rejects with 403. If registered, it processes the data and routes it to the device owner's dashboard.

The server immediately runs **two parallel analyses**:
1. Signal Quality Check
2. Feature Extraction

---

## Step 3: Signal Quality Check

**File:** `server.py` — `check_signal_quality()`

This checks if the EEG signal is usable before doing anything else.

```
Input: [1802, 1815, 1798, 1830, ...]  (256 raw ADC values)
```

### Check 1: Flat Signal (Electrode Detached)

```python
np.std(data) < 5    # Standard deviation too low = flat line
```

- If the signal barely changes, the electrode is probably off
- **Penalty:** score -50, quality = "bad"

### Check 2: Clipping (Signal Saturated)

```python
clip_count = np.sum((data < 10) | (data > 4085))
if clip_count > len(data) * 0.10:   # More than 10% clipped
```

- Values near 0 or 4095 mean the amplifier is saturated
- **Penalty:** score -30, quality = "bad"

### Check 3: 50Hz Mains Noise

```python
fft_vals = np.abs(np.fft.rfft(data))            # FFT of raw signal
fft_freq = np.fft.rfftfreq(len(data), 1/256)    # Frequency bins
idx_50hz = np.argmin(np.abs(fft_freq - 50))     # Find 50Hz bin
noise_50hz = fft_vals[idx_50hz] / total_power    # Ratio of 50Hz power
```

- Electrical mains interference at 50Hz (India/Europe)
- **Penalty:** score -20, quality = "warn"

### Check 4: High Variance (Movement Artifact)

```python
np.std(data) > 2000   # Huge amplitude swings
```

- Head movement, jaw clenching, blinking
- **Penalty:** score -15, quality = "warn"

### Quality Output

```json
{
  "quality": "good",        // "good", "warn", or "bad"
  "std": 45.23,             // Standard deviation
  "clipping": 3,            // Number of clipped samples
  "noise_50hz": 12.5,       // 50Hz power as % of total
  "issues": [],             // List of detected problems
  "score": 100              // 0-100 quality score
}
```

---

## Step 4: Feature Extraction (Frequency Band Powers)

**File:** `server.py` — `extract_features()`

This is the core DSP pipeline that separates the brainwave frequencies.

### 4a. Remove DC Offset

```python
data = np.array(samples, dtype=float)
data -= np.mean(data)    # Center around zero
```

The raw ADC has a DC offset (~2048). Subtracting the mean centers the signal at 0.

### 4b. Bandpass Filter (0.5-45 Hz)

```python
nyquist = SAMPLING_RATE / 2          # = 128 Hz
low = 0.5 / nyquist                  # = 0.0039
high = 45 / nyquist                  # = 0.3516
b, a = signal.butter(4, [low, high], btype='bandpass')
filtered = signal.filtfilt(b, a, data)
```

- **4th-order Butterworth bandpass** filter
- Keeps only 0.5-45 Hz (the EEG range)
- Removes: DC drift (<0.5 Hz), muscle artifacts (>45 Hz), powerline noise outside band
- `filtfilt` = zero-phase filtering (no time delay)

### 4c. Welch's Method — Power Spectral Density

```python
freqs, psd = welch(filtered, fs=256, nperseg=256)
```

- Splits the 1-second signal into overlapping segments
- Computes FFT of each segment
- Averages the power spectra
- **Output:** `freqs` = frequency bins (0, 1, 2, ... 128 Hz), `psd` = power at each frequency

### 4d. Band Power Calculation

```python
BANDS = {
    "delta": (0.5, 4),    # Deep sleep
    "theta": (4, 8),      # Drowsiness, creativity
    "alpha": (8, 13),     # Relaxation, calm
    "beta":  (13, 30),    # Focus, active thinking
    "gamma": (30, 45),    # Higher cognition
}

for name, band_range in BANDS.items():
    band_mask = (freqs >= band_range[0]) & (freqs <= band_range[1])
    powers[name] = np.mean(psd[band_mask])
```

For each band, it averages the PSD values within that frequency range.

### 4e. Normalize to Percentages

```python
total = sum(powers.values()) + 1e-9
normalized = {k: round(v / total * 100, 2) for k, v in powers.items()}
```

### Feature Output

```json
{
  "alpha": 35.2,      // 35.2% of total power
  "beta": 28.1,       // 28.1%
  "theta": 18.5,      // 18.5%
  "delta": 12.0,      // 12.0%
  "gamma": 6.2,       // 6.2%
  "variance": 1234.56 // Signal variance
}
```

---

## Step 5: ML Prediction

**File:** `server.py` — `train_endpoint()`

If signal quality is not "bad", the model predicts the emotion.

### 5a. Compute Derived Features

```python
alpha_beta_ratio = alpha / (beta + 0.1)      # Relaxation vs focus ratio
theta_beta_ratio = theta / (beta + 0.1)      # Drowsiness vs focus ratio
high_freq_power = beta + gamma                # Active thinking power
low_freq_power = alpha + theta                # Calm/drowsy power
```

### 5b. Build Feature Vector (11 features)

```python
X = [[alpha, beta, theta, delta, gamma,
      variance, signal_quality,
      alpha_beta_ratio, theta_beta_ratio,
      high_freq_power, low_freq_power]]
```

### 5c. Predict

```python
pred = model.predict(X)[0]           # Random Forest classifier
proba = model.predict_proba(X)[0]    # Confidence scores
emotion = le.inverse_transform([pred])[0]  # "Relaxed", "Focused", etc.
confidence = max(proba) * 100        # e.g., 87.3%
```

---

## Step 6: Dashboard Displays Results

**File:** `dashboard.html` — polls `GET /latest` every 1 second

The dashboard receives everything and renders:

```
┌─────────────────────────────────────────────────┐
│  Connection: ● Connected                        │
│  Signal: Live         Model: Active             │
├─────────────────────────────────────────────────┤
│                                                 │
│  ╔═══════════════════════════════════════╗       │
│  ║  ~~~~~~ Waveform Canvas ~~~~~~       ║       │
│  ║  (last 500 samples from waveData)    ║       │
│  ╚═══════════════════════════════════════╝       │
│                                                 │
│  Emotion: 😌 Relaxed focus        Confidence    │
│           Calm brain state         87.3%        │
│                                                 │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐        │
│  │ Alpha    │ │ Beta     │ │ Theta    │        │
│  │ ████████ │ │ ██████   │ │ ████     │        │
│  │ 35.2%    │ │ 28.1%    │ │ 18.5%    │        │
│  └──────────┘ └──────────┘ └──────────┘        │
│                                                 │
│  Signal Quality: GOOD    Noise: 12.5%          │
│  Clipping: 3             Std Dev: 45.23         │
└─────────────────────────────────────────────────┘
```

---

## Summary: One Second of Data

| Step | Where | What Happens |
|------|-------|-------------|
| **1. Sampling** | ESP32 | `analogRead()` 256 times at 256Hz → raw ADC values (0-4095) |
| **2. Send** | ESP32 → Server | HTTP POST with JSON `{"samples":[...], "timestamp":...}` |
| **3. Quality** | Server | Check flat signal, clipping, 50Hz noise, variance |
| **4. Filter** | Server | Butterworth bandpass (0.5-45 Hz) removes noise |
| **5. FFT** | Server | Welch's method → power at each frequency |
| **6. Bands** | Server | Average power in delta/theta/alpha/beta/gamma ranges |
| **7. Predict** | Server | Random Forest classifier → emotion + confidence |
| **8. Display** | Dashboard | Waveform, band bars, emotion badge, quality indicators |

---

## Brainwave Bands Reference

| Band | Frequency | Mental State | When Dominant |
|------|-----------|-------------|---------------|
| Delta | 0.5-4 Hz | Deep sleep | Unconscious, deep meditation |
| Theta | 4-8 Hz | Drowsiness | Light sleep, creativity, daydreaming |
| Alpha | 8-13 Hz | Relaxation | Eyes closed, calm, meditative |
| Beta | 13-30 Hz | Focus | Active thinking, concentration, alert |
| Gamma | 30-45 Hz | Higher cognition | Problem solving, peak awareness |

---

## Key Constants

| Constant | Value | Description |
|----------|-------|-------------|
| `SAMPLING_RATE` | 256 Hz | ESP32 ADC sampling rate |
| `BATCH_SIZE` | 256 samples | Samples per HTTP request (1 second) |
| `ADC_RESOLUTION` | 12-bit (0-4095) | ESP32 analog input range |
| `BANDPASS_RANGE` | 0.5-45 Hz | EEG frequency range kept by filter |
| `FLAT_SIGNAL_STD` | < 5 | Threshold for detached electrode |
| `CLIPPING_THRESHOLD` | > 10% | Ratio of saturated samples |
| `NOISE_50HZ_THRESHOLD` | > 50% | 50Hz power ratio |
| `HIGH_VARIANCE_THRESHOLD` | > 2000 | Movement artifact detection |

---

## Guardian System Flow

The guardian system enables elderly care monitoring by allowing guardians to view connected users' live EEG data.

### Connection Workflow

```
1. Guardian registers (/auth/guardian/signup)
2. User shares their User ID (USR-XXXXXX) with guardian
3. Guardian searches for user (/api/guardian/search_user)
4. Guardian sends connection request (/api/guardian/send_request)
5. User sees pending request on dashboard (/api/user/requests)
6. User accepts request (/api/user/accept_request)
7. Guardian can now view user's live EEG (/api/guardian/user_data)
```

### Data Flow

```
User's ESP32 → POST /data → Server → user_eeg_data[user_id]
                                           │
Guardian Dashboard → GET /api/guardian/user_data → Server → verify mapping → return eeg_data
```

### Database Tables

| Table | Purpose |
|-------|---------|
| `users` | User accounts (with user_id) |
| `guardians` | Guardian accounts |
| `guardian_requests` | Connection requests (pending/accepted/rejected) |
| `guardian_user_mapping` | Active guardian-user connections |
