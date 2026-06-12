import serial
import csv
import time
import os

# Update with your ESP32's actual COM port
SERIAL_PORT = 'COM5'  
BAUD_RATE = 115200

# --- THE ESP32 BUG FIX ---
ser = serial.Serial(SERIAL_PORT, BAUD_RATE)
ser.setDTR(False) # Prevents the ESP32 from resetting
ser.setRTS(False) # Prevents the ESP32 from resetting
time.sleep(2)     # Give the ESP32 a second to boot up
# -------------------------

# 1. Define your folder path
save_dir = 'data/raw_eeg'
# 2. Tell Python to create the folders if they don't exist yet
os.makedirs(save_dir, exist_ok=True)

# 3. Define the full file path
file_path = os.path.join(save_dir, 'user_baseline.csv')

# Create the raw data file for the ML pipeline
with open(file_path, mode='w', newline='') as file:
    writer = csv.writer(file)
    writer.writerow(["Timestamp", "EEG_Microvolts"])
    
    print("Recording brainwaves... Focus on your mental password.")
    
    # Record for exactly 60 seconds to build the baseline
    start_time = time.time()
    while time.time() - start_time < 60:
        if ser.in_waiting > 0:
            # Read the incoming ESP32 data and ignore bootloader garbage bytes
            line = ser.readline().decode('utf-8', errors='ignore').strip()
            
            # Only write to the CSV if the line isn't blank
            if line:  
                writer.writerow([time.time(), line])

print(f"Data collection complete. File saved to {file_path}")