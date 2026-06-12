import serial
import time
import numpy as np
from scipy.signal import iirnotch, butter, filtfilt, welch
from scipy.integrate import simpson

# --- 1. THE MASTER KEY (Your Baseline) ---
BASELINE_ALPHA = 23.0
BASELINE_BETA = 44.7
TOLERANCE = 0.30  # Allow a 30% natural variance in your thoughts

# --- 2. Hardware Setup ---
SERIAL_PORT = 'COM5'  
BAUD_RATE = 115200
FS = 250.0  

print("Connecting to ESP32...")
ser = serial.Serial(SERIAL_PORT, BAUD_RATE)
ser.setDTR(False) 
ser.setRTS(False) 
time.sleep(2)

print("\nSYSTEM LOCKED.")
print("Focus on your mental password. Recording 10 seconds of live data...")

# --- 3. Live Data Collection ---
live_data = []
start_time = time.time()

while time.time() - start_time < 10:
    if ser.in_waiting > 0:
        line = ser.readline().decode('utf-8', errors='ignore').strip()
        if line:
            try:
                live_data.append(float(line))
            except ValueError:
                pass

print("Processing brainwaves...")
raw_signal = np.array(live_data)

# --- 4. Live Filtering (Match the baseline pipeline) ---
# Notch (50Hz) and Bandpass (4-50Hz)
b_notch, a_notch = iirnotch(50.0, 30.0, FS)
signal_notched = filtfilt(b_notch, a_notch, raw_signal)

b_band, a_band = butter(4, [4.0 / (0.5 * FS), 50.0 / (0.5 * FS)], btype='band')
clean_signal = filtfilt(b_band, a_band, signal_notched)

# --- 5. Live Feature Extraction ---
# Use the same nperseg as the baseline to ensure scale matches
frequencies, psd = welch(clean_signal, FS, nperseg=int(FS*2))

alpha_idx = np.logical_and(frequencies >= 8, frequencies <= 12)
beta_idx = np.logical_and(frequencies >= 13, frequencies <= 30)

live_alpha = simpson(y=psd[alpha_idx], x=frequencies[alpha_idx])
live_beta = simpson(y=psd[beta_idx], x=frequencies[beta_idx])

# --- 6. The Authentication Logic ---
print(f"\nLive Alpha: {live_alpha:.1f} | Live Beta: {live_beta:.1f}")

alpha_diff = abs(live_alpha - BASELINE_ALPHA) / BASELINE_ALPHA
beta_diff = abs(live_beta - BASELINE_BETA) / BASELINE_BETA

if alpha_diff <= TOLERANCE and beta_diff <= TOLERANCE:
    print("\n===============================")
    print("   ✅ ACCESS GRANTED ✅")
    print("   Identity Verified.")
    print("===============================\n")
else:
    print("\n===============================")
    print("   ❌ ACCESS DENIED ❌")
    print("   Biometric Mismatch Detected.")
    print("===============================\n")

ser.close()