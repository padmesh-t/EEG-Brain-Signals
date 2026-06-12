"""
Record EEG baseline for brain authentication via WiFi.

Usage:
  1. Make sure the ESP32 is connected and sending data to the server
  2. Run: python record_baseline.py
  3. Focus on your mental password for 10 seconds
  4. Baseline is saved to brain-auth/baseline.json
"""

import requests
import json
import time
import sys

SERVER_URL = "http://localhost:8000"
BASELINE_FILE = "brain-auth/baseline.json"
COLLECTION_SECONDS = 10


def main():
    print("=" * 50)
    print("  NeuroSense - Baseline Recording")
    print("=" * 50)
    print()
    print("This will record your brainwave signature for")
    print(f"{COLLECTION_SECONDS} seconds. Focus on your mental password.")
    print()
    input("Press ENTER when ready to start...")
    print()

    # Tell server to start collecting baseline data
    try:
        resp = requests.post(f"{SERVER_URL}/auth/baseline/start", timeout=5)
        if resp.status_code != 200:
            print(f"Error starting baseline: {resp.text}")
            sys.exit(1)
    except requests.ConnectionError:
        print("Cannot connect to server. Make sure 'python server.py' is running.")
        sys.exit(1)

    print("Recording brainwaves... Focus on your mental password!")
    print()

    # Countdown
    for remaining in range(COLLECTION_SECONDS, 0, -1):
        bar = "#" * (COLLECTION_SECONDS - remaining + 1)
        empty = "." * (remaining - 1)
        print(f"\r  [{bar}{empty}] {remaining}s remaining", end="", flush=True)
        time.sleep(1)

    print("\r  [" + "#" * COLLECTION_SECONDS + "] Done!        ")
    print()

    # Tell server to stop and compute baseline
    try:
        resp = requests.post(f"{SERVER_URL}/auth/baseline/stop", timeout=10)
        if resp.status_code != 200:
            print(f"Error stopping baseline: {resp.text}")
            sys.exit(1)

        result = resp.json()

        if not result.get("success"):
            print(f"Baseline failed: {result.get('error', 'Unknown error')}")
            sys.exit(1)

        baseline = {
            "alpha_power": result["alpha_power"],
            "beta_power": result["beta_power"],
            "tolerance": 0.30,
            "recorded_at": result.get("recorded_at"),
            "user": "default",
            "samples_collected": result.get("samples_collected", 0),
        }

        with open(BASELINE_FILE, "w") as f:
            json.dump(baseline, f, indent=2)

        print("Baseline saved successfully!")
        print(f"  Alpha Power: {baseline['alpha_power']:.2f}")
        print(f"  Beta Power:  {baseline['beta_power']:.2f}")
        print(f"  File:        {BASELINE_FILE}")
        print()
        print("You can now use brain authentication to access the dashboard.")

    except requests.ConnectionError:
        print("Lost connection to server.")
        sys.exit(1)


if __name__ == "__main__":
    main()
