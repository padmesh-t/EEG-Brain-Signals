# noise_check.py — run this before anything else
# Visualizes raw EEG signal from ESP32 via Serial (USB)
#
# Usage:
#   1. Upload HardwareTest.ino to ESP32
#   2. Run this script: python noise_check.py
#   3. Check COM port matches your ESP32
#
import serial
import matplotlib.pyplot as plt
import matplotlib.animation as animation

# Change COM port to match your ESP32
# Windows: 'COM3', 'COM7', etc.
# Mac/Linux: '/dev/ttyUSB0', '/dev/tty.usbserial-*'
SERIAL_PORT = 'COM7'
BAUD_RATE = 115200

ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)

fig, ax = plt.subplots()
xs, ys = [], []

def animate(i, xs, ys):
    try:
        line = ser.readline().decode('utf-8').strip()
        if ',' in line:
            # Format: "raw,filtered" — take the raw value
            raw_str = line.split(',')[0]
            if raw_str.isdigit():
                xs.append(i)
                ys.append(int(raw_str))
        elif line.isdigit():
            # Format: just a number
            xs.append(i)
            ys.append(int(line))
    except Exception:
        pass

    if len(xs) > 200:
        xs = xs[-200:]
        ys = ys[-200:]

    if ys:
        ax.clear()
        ax.plot(ys, 'c-', linewidth=0.8)
        ax.set_ylim(0, 4095)
        ax.set_title(f'Raw EEG — {SERIAL_PORT} @ {BAUD_RATE} baud')
        ax.set_ylabel('ADC Value')
        ax.set_xlabel('Sample')
        ax.grid(True, alpha=0.3)

ani = animation.FuncAnimation(fig, animate, fargs=(xs, ys), interval=10)
plt.tight_layout()
plt.show()
