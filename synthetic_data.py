import numpy as np
import pandas as pd

# Option A: 2-class model — Relaxed and Focused only
# Profiles based on REAL EEG data from BioAmp EXG Pill + ESP32
# Delta dominates (78%), alpha/beta are small (5-7%)
# Differences between states are subtle but learnable
EMOTION_PROFILES = {
    "Relaxed": {
        # Relaxed: higher alpha, lower beta
        "alpha": (7.5, 3.0),   # alpha goes UP when relaxed
        "beta": (3.5, 2.0),    # beta goes DOWN when relaxed
        "theta": (6.0, 3.0),
        "delta": (79.0, 10.0), # delta still dominates
        "gamma": (2.5, 1.5),
    },
    "Focused": {
        # Focused: lower alpha, higher beta
        "alpha": (4.0, 2.5),   # alpha goes DOWN when focused
        "beta": (6.5, 3.0),    # beta goes UP when focused
        "theta": (7.0, 3.5),
        "delta": (78.0, 12.0), # delta similar
        "gamma": (3.5, 2.0),
    },
}


def generate_synthetic_data(n_per_class=1500, noise_factor=1.0):
    rows = []
    for emotion, bands in EMOTION_PROFILES.items():
        for _ in range(n_per_class):
            powers = {}
            for name, (mean, std) in bands.items():
                powers[name] = max(0.1, np.random.normal(mean, std) * noise_factor)

            total = sum(powers.values())
            normalized = {k: round(v / total * 100, 2) for k, v in powers.items()}

            # Variance matches real data range (20-800, avg ~100)
            variance = round(np.random.lognormal(mean=4.5, sigma=0.8), 4)
            variance = min(variance, 10000)  # cap outliers

            # Signal quality 80-100 (real data is mostly 100)
            signal_quality = round(np.random.uniform(80, 100), 1)

            rows.append({
                **normalized,
                "variance": variance,
                "signal_quality": signal_quality,
                "emotion": emotion,
            })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    df = generate_synthetic_data(n_per_class=1500)
    df.to_csv("synthetic_eeg.csv", index=False)
    print(f"Generated {len(df)} synthetic samples")
    print(df["emotion"].value_counts().to_string())
    print("\nBand power averages:")
    print(df.groupby("emotion")[["alpha", "beta", "theta", "delta", "gamma"]].mean().round(2).to_string())
