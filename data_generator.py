"""Synthetic (SIMULATED) wireless scan dataset generator.

IMPORTANT: Everything produced here is simulated. No real-world RF measurement
is involved. Each row imitates one scan observation of a Wi-Fi style channel.
The `interference_level` label is derived from a documented scoring rule plus
random noise, so models trained on it learn the simulation, not real radio
behaviour.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RISK_LABELS = ["Low", "Medium", "High"]

# Scenario parameters: share of 2.4 GHz rows and the mean congestion level (0..1).
SCENARIOS = {
    "balanced": {"label": "Balanced mix", "p_24": 0.5, "congestion": 0.40,
                 "description": "Mixed 2.4 GHz and 5 GHz scans with moderate congestion."},
    "congested_2g": {"label": "Congested 2.4 GHz", "p_24": 0.9, "congestion": 0.65,
                     "description": "Mostly 2.4 GHz scans in a crowded environment."},
    "clean_5g": {"label": "Clean 5 GHz", "p_24": 0.1, "congestion": 0.22,
                 "description": "Mostly 5 GHz scans with light traffic."},
    "mixed_interference": {"label": "Mixed interference", "p_24": 0.55, "congestion": 0.50,
                           "description": "Wide spread of conditions, used for model training."},
}

CHANNELS_24 = np.arange(1, 14)
# Channels 1, 6 and 11 are the non-overlapping choices, so they are used more often.
WEIGHTS_24 = np.array([.17, .03, .03, .03, .04, .17, .04, .03, .03, .04, .17, .02, .02])
WEIGHTS_24 = WEIGHTS_24 / WEIGHTS_24.sum()
CHANNELS_5 = np.array([36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120,
                       124, 128, 132, 136, 140, 149, 153, 157, 161, 165])


def risk_score(snr, util, overlap, retry, bw, is_24):
    """Documented rule used to label simulated rows (0 = calm ... ~1 = severe)."""
    a = np.clip((25.0 - snr) / 25.0, -0.4, 1.2)   # low SNR -> more risk
    b = np.clip(util / 100.0, 0, 1)                # busy channel
    c = np.clip(overlap, 0, 12) / 12.0             # overlapping networks
    d = np.clip(retry / 40.0, 0, 1.5)              # retransmissions
    e = 0.08 * (bw >= 80) + 0.05 * is_24           # wide channels / crowded band
    return 0.32 * a + 0.28 * b + 0.18 * c + 0.17 * d + e


def score_to_label(score):
    return np.where(score < 0.30, "Low", np.where(score < 0.50, "Medium", "High"))


def generate_dataset(n: int = 1000, scenario: str = "balanced", seed: int | None = 42,
                     include_labels: bool = True) -> pd.DataFrame:
    """Create `n` simulated scan records for the chosen scenario."""
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{scenario}'.")
    cfg = SCENARIOS[scenario]
    rng = np.random.default_rng(seed)

    is_24 = rng.random(n) < cfg["p_24"]
    freq = np.empty(n)
    bw = np.empty(n)
    n24 = int(is_24.sum())
    ch24 = rng.choice(CHANNELS_24, size=n24, p=WEIGHTS_24)
    freq[is_24] = 2407 + 5 * ch24
    bw[is_24] = rng.choice([20, 40], size=n24, p=[0.82, 0.18])
    ch5 = rng.choice(CHANNELS_5, size=n - n24)
    freq[~is_24] = 5000 + 5 * ch5
    bw[~is_24] = rng.choice([20, 40, 80, 160], size=n - n24, p=[0.3, 0.3, 0.33, 0.07])

    # Simulated timestamps over one day; evenings are busier (diurnal congestion).
    seconds = np.sort(rng.integers(0, 24 * 3600, size=n))
    hour = seconds / 3600.0
    diurnal = 0.12 * np.sin((hour - 9) / 24 * 2 * np.pi)
    base = cfg["congestion"] + 0.12 * is_24
    congestion = np.clip(rng.beta(2.2, 2.2, n) * 0.9 + (base - 0.45) + diurnal, 0.02, 0.98)

    util = np.clip(congestion * 100 + rng.normal(0, 8, n), 1, 100)
    overlap = rng.poisson(np.where(is_24, 5.0, 1.8) * (0.4 + 1.6 * congestion))
    noise = np.clip(-97 + 13 * congestion + 2.0 * is_24 + rng.normal(0, 2.0, n), -110, -70)
    rssi = np.clip(rng.normal(-62, 12, n) - 4 * (~is_24) + 2 * np.log2(bw / 20), -95, -28)
    snr = rssi - noise
    retry = np.clip(2 + 30 * congestion ** 1.3 + np.maximum(0, 15 - snr) * 0.9
                    + rng.normal(0, 3, n), 0, 80)

    start = pd.Timestamp("2026-01-01 00:00:00")
    df = pd.DataFrame({
        "timestamp": (start + pd.to_timedelta(seconds, unit="s")).strftime("%Y-%m-%d %H:%M:%S"),
        "frequency_mhz": freq.astype(float),
        "rssi_dbm": np.round(rssi, 1),
        "noise_dbm": np.round(noise, 1),
        "bandwidth_mhz": bw.astype(float),
        "channel_utilization_pct": np.round(util, 1),
        "overlapping_signals": overlap.astype(int),
        "retry_rate_pct": np.round(retry, 1),
    })
    if include_labels:
        score = risk_score(df.rssi_dbm - df.noise_dbm, util, overlap, retry, bw, is_24)
        score = score + rng.normal(0, 0.07, n)  # label noise keeps the task non-trivial
        df["interference_level"] = score_to_label(score)
    df["data_source"] = "simulated"
    return df


# Sample files shipped in /data (key -> (filename, scenario, rows, seed, labels, description)).
SAMPLE_FILES = {
    "balanced": ("sample_balanced.csv", "balanced", 1500, 101, True,
                 "Balanced mix of 2.4 GHz and 5 GHz scans, labelled."),
    "congested_2g": ("sample_congested_2g.csv", "congested_2g", 1200, 102, True,
                     "Crowded 2.4 GHz environment, labelled."),
    "clean_5g": ("sample_clean_5g.csv", "clean_5g", 1000, 103, True,
                 "Light-traffic 5 GHz environment, labelled."),
    "unlabeled": ("sample_unlabeled.csv", "mixed_interference", 800, 104, False,
                  "Unlabelled scans: risk is predicted by the model."),
}
