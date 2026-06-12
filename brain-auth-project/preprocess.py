import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from scipy.signal import iirnotch, butter, filtfilt, welch
from scipy.integrate import simpson

# --- Configuration ---
FS = 250.0  
FILE_PATH = 'data/raw_eeg/user_baseline.csv'

# --- 1. Load the Data ---
try:
    df = pd.read_csv(FILE_PATH)
    raw_signal = pd.to_numeric(df['EEG_Microvolts'], errors='coerce').dropna().values
    print(f"Loaded {len(raw_signal)} data points.")
except FileNotFoundError:
    print("Error: Could not find user_baseline.csv.")
    exit()

# --- 2. Digital Filtering ---
# Notch Filter (50 Hz)
b_notch, a_notch = iirnotch(50.0, 30.0, FS)
signal_notched = filtfilt(b_notch, a_notch, raw_signal)

# Bandpass Filter (UPDATED: 4 Hz to 50 Hz to remove blinks)
lowcut = 4.0  
highcut = 50.0
b_band, a_band = butter(4, [lowcut / (0.5 * FS), highcut / (0.5 * FS)], btype='band')
clean_signal = filtfilt(b_band, a_band, signal_notched)

# --- 3. Feature Extraction (Calculating the Password) ---
frequencies, psd = welch(clean_signal, FS, nperseg=int(FS*2))

# Find intersecting values for Alpha (8-12 Hz) and Beta (13-30 Hz)
alpha_idx = np.logical_and(frequencies >= 8, frequencies <= 12)
beta_idx = np.logical_and(frequencies >= 13, frequencies <= 30)

# Calculate absolute power in each band
alpha_power = simpson(y=psd[alpha_idx], x=frequencies[alpha_idx])
beta_power = simpson(y=psd[beta_idx], x=frequencies[beta_idx])

print("\n=== YOUR BIOMETRIC SIGNATURE ===")
print(f"Alpha Power: {alpha_power:.2f}")
print(f"Beta Power:  {beta_power:.2f}")
print("================================\n")

# --- 4. Visualization ---
plt.figure(figsize=(12, 6))

plt.subplot(2, 1, 1)
plt.plot(np.arange(len(clean_signal[:int(FS*2)])) / FS, clean_signal[:int(FS*2)], color='teal')
plt.title("Cleaned EEG Signal (Blinks Removed)")
plt.xlabel("Time (Seconds)")
plt.ylabel("Amplitude (uV)")

plt.subplot(2, 1, 2)
plt.plot(frequencies, psd, color='darkorange')
plt.title("Power Spectral Density")
plt.xlabel("Frequency (Hz)")
plt.ylabel("Power")
plt.xlim(0, 50) 
plt.axvspan(8, 12, color='green', alpha=0.2, label=f'Alpha ({alpha_power:.1f})')
plt.axvspan(13, 30, color='blue', alpha=0.2, label=f'Beta ({beta_power:.1f})')
plt.legend()

plt.tight_layout()
plt.show()