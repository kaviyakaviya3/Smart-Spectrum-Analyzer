"""Signal processing with NumPy and SciPy.

Two groups of algorithms:

1. Spectrum analysis of scan records: composite spectrum construction, Savitzky-Golay
   smoothing, peak detection (scipy.signal.find_peaks / peak_widths), noise floor
   estimation, channel occupancy and RSSI / SNR / noise / bandwidth statistics.
2. A simulated IQ capture lab: synthetic complex baseband carriers plus noise,
   Welch power spectral density (scipy.signal.welch), occupied bandwidth and SNR.

All inputs in the app are measurements supplied by the user or SIMULATED data.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import signal

# ---------------------------------------------------------------- unit helpers

def dbm_to_mw(dbm):
    return np.power(10.0, np.asarray(dbm, dtype=float) / 10.0)


def mw_to_dbm(mw):
    return 10.0 * np.log10(np.maximum(np.asarray(mw, dtype=float), 1e-18))


def snr_db(rssi_dbm, noise_dbm):
    """Signal-to-noise ratio in dB: RSSI minus noise floor (both in dBm)."""
    return np.asarray(rssi_dbm, dtype=float) - np.asarray(noise_dbm, dtype=float)


# ---------------------------------------------------------------- band handling

BANDS = {
    "2.4 GHz": (2300, 2500),
    "5 GHz": (5100, 5900),
    "6 GHz": (5925, 7200),
}


def band_of(freq_mhz: float) -> str:
    for name, (lo, hi) in BANDS.items():
        if lo <= freq_mhz <= hi:
            return name
    return "Other"


def channel_number(freq_mhz: float, band: str):
    """Wi-Fi style channel number for a centre frequency (None when not applicable)."""
    if band == "2.4 GHz":
        return 14 if abs(freq_mhz - 2484) < 1 else int(round((freq_mhz - 2407) / 5))
    if band == "5 GHz":
        return int(round((freq_mhz - 5000) / 5))
    if band == "6 GHz":
        return int(round((freq_mhz - 5950) / 5))
    return None


# ---------------------------------------------------------------- spectrum building

def _spectral_mask_db(freq_grid, centre, bw):
    """Flat-top mask: 0 dB inside the channel, 40 dB roll-off over 0.75 x bandwidth."""
    dist = np.abs(freq_grid - centre) - bw / 2.0
    drop = np.where(dist <= 0, 0.0, 40.0 * dist / (0.75 * bw))
    return -np.minimum(drop, 40.0)


def build_spectrum(df_band: pd.DataFrame, f_lo: float, f_hi: float, max_points: int = 900):
    """Build average and max-hold composite spectra (dBm) for one band.

    Records sharing the same centre frequency and bandwidth are treated as repeated
    observations of one signal. Distinct signals add in linear power (mW) on top
    of the mean noise floor. This is an approximation intended for visual analysis.
    """
    step = max(1.0, (f_hi - f_lo) / max_points)
    grid = np.arange(f_lo, f_hi + step, step)

    noise_mw = float(np.mean(dbm_to_mw(df_band["noise_dbm"].to_numpy())))
    avg_mw = np.full_like(grid, noise_mw, dtype=float)
    max_mw = np.full_like(grid, noise_mw, dtype=float)

    groups = df_band.groupby(["frequency_mhz", "bandwidth_mhz"])["rssi_dbm"]
    for (centre, bw), series in groups:
        mask = dbm_to_mw(_spectral_mask_db(grid, centre, bw))
        avg_mw += float(dbm_to_mw(series.to_numpy()).mean()) * mask  # mean power in mW
        max_mw += float(dbm_to_mw(series.max())) * mask
    return grid, mw_to_dbm(avg_mw), mw_to_dbm(max_mw)


def smooth_trace(trace_dbm: np.ndarray, window: int = 9, order: int = 2) -> np.ndarray:
    """Savitzky-Golay smoothing; falls back to the raw trace for very short inputs."""
    window = min(window, len(trace_dbm) - (1 - len(trace_dbm) % 2))
    if window < order + 2:
        return trace_dbm.copy()
    if window % 2 == 0:
        window -= 1
    return signal.savgol_filter(trace_dbm, window_length=window, polyorder=order)


def estimate_noise_floor(trace_dbm: np.ndarray) -> float:
    """Noise floor estimate: median of the quietest 10% of spectrum bins."""
    cutoff = np.percentile(trace_dbm, 10)
    return float(np.median(trace_dbm[trace_dbm <= cutoff]))


def detect_peaks(grid, trace_dbm, min_prominence_db: float = 6.0, max_peaks: int = 25):
    """Find spectral peaks and their -3 dB width using SciPy."""
    step = float(grid[1] - grid[0]) if len(grid) > 1 else 1.0
    idx, props = signal.find_peaks(trace_dbm, prominence=min_prominence_db)
    if len(idx) == 0:
        return []
    widths = signal.peak_widths(trace_dbm, idx, rel_height=0.5, prominence_data=(
        props["prominences"], props["left_bases"], props["right_bases"]))[0]
    peaks = [{
        "frequency_mhz": round(float(grid[i]), 1),
        "level_dbm": round(float(trace_dbm[i]), 1),
        "prominence_db": round(float(p), 1),
        "width_mhz": round(float(w * step), 1),
    } for i, p, w in zip(idx, props["prominences"], widths)]
    peaks.sort(key=lambda p: p["level_dbm"], reverse=True)
    return peaks[:max_peaks]


# ---------------------------------------------------------------- statistics

def describe(series: pd.Series) -> dict | None:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if s.empty:
        return None
    return {"mean": round(float(s.mean()), 2), "median": round(float(s.median()), 2),
            "min": round(float(s.min()), 2), "max": round(float(s.max()), 2),
            "std": round(float(s.std(ddof=0)), 2), "count": int(s.size)}


def histogram(series: pd.Series, bins: int = 15) -> dict | None:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if s.empty:
        return None
    if s.nunique() == 1:
        v = float(s.iloc[0])
        return {"labels": [f"{v:.1f}"], "counts": [int(s.size)]}
    counts, edges = np.histogram(s, bins=bins)
    labels = [f"{(edges[i] + edges[i + 1]) / 2:.1f}" for i in range(len(counts))]
    return {"labels": labels, "counts": [int(c) for c in counts]}


def snr_quality_counts(snr: pd.Series) -> dict:
    """Standard rule-of-thumb SNR bands."""
    s = pd.to_numeric(snr, errors="coerce").dropna()
    return {
        "Excellent (>= 40 dB)": int((s >= 40).sum()),
        "Good (25-40 dB)": int(((s >= 25) & (s < 40)).sum()),
        "Fair (15-25 dB)": int(((s >= 15) & (s < 25)).sum()),
        "Poor (< 15 dB)": int((s < 15).sum()),
    }


def time_trend(df: pd.DataFrame, max_bins: int = 72) -> dict | None:
    """Average RSSI / SNR / high-risk share over time (needs valid timestamps)."""
    if "timestamp" not in df or df["timestamp"].isna().all():
        return None
    ts = pd.to_datetime(df["timestamp"], errors="coerce")
    ok = ts.notna()
    if ok.sum() < 2:
        return None
    work = df[ok].copy()
    work["_ts"] = ts[ok]
    span = work["_ts"].max() - work["_ts"].min()
    freq = "h" if span <= pd.Timedelta(days=3) else "D"
    work["_bin"] = work["_ts"].dt.floor(freq)
    grouped = work.groupby("_bin")
    out = pd.DataFrame({
        "avg_rssi": grouped["rssi_dbm"].mean(),
        "avg_snr": grouped["snr_db"].mean(),
        "high_risk_pct": grouped["predicted_risk"].apply(lambda s: 100.0 * (s == "High").mean()),
    }).tail(max_bins)
    fmt = "%m-%d %H:%M" if freq == "h" else "%Y-%m-%d"
    return {
        "labels": [t.strftime(fmt) for t in out.index],
        "avg_rssi": [round(float(v), 2) for v in out["avg_rssi"]],
        "avg_snr": [round(float(v), 2) for v in out["avg_snr"]],
        "high_risk_pct": [round(float(v), 1) for v in out["high_risk_pct"]],
    }


def channel_table(df_band: pd.DataFrame, band: str) -> list[dict]:
    """Per-channel occupancy and interference summary (needs predicted_risk column)."""
    rows = []
    for freq, g in df_band.groupby("frequency_mhz"):
        rows.append({
            "channel": channel_number(freq, band),
            "frequency_mhz": float(freq),
            "records": int(len(g)),
            "avg_rssi_dbm": round(float(g["rssi_dbm"].mean()), 1),
            "avg_snr_db": round(float(g["snr_db"].mean()), 1),
            "avg_utilization_pct": (None if g["channel_utilization_pct"].isna().all()
                                    else round(float(g["channel_utilization_pct"].mean()), 1)),
            "high_risk_pct": round(100.0 * float((g["predicted_risk"] == "High").mean()), 1),
            "risk_index": round(float(g["risk_index"].mean()), 1),
        })
    rows.sort(key=lambda r: (r["channel"] is None, r["channel"]))
    return rows


# ---------------------------------------------------------------- full analysis

def analyse_records(df: pd.DataFrame) -> dict:
    """Run the complete analysis on a DataFrame that already holds model output.

    Expected columns: frequency_mhz, rssi_dbm, noise_dbm, bandwidth_mhz,
    channel_utilization_pct, overlapping_signals, retry_rate_pct, timestamp,
    snr_db, predicted_risk, confidence, risk_index.
    """
    df = df.copy()
    df["band"] = df["frequency_mhz"].apply(band_of)

    bands = {}
    for band, g in df.groupby("band"):
        lo, hi = (BANDS[band] if band in BANDS else (g.frequency_mhz.min() - 40, g.frequency_mhz.max() + 40))
        # Narrow the plotted range to where signals actually are (with a margin).
        f_lo = max(lo, float(g.frequency_mhz.min() - g.bandwidth_mhz.max() * 1.2 - 10))
        f_hi = min(hi, float(g.frequency_mhz.max() + g.bandwidth_mhz.max() * 1.2 + 10))
        grid, avg_dbm, max_dbm = build_spectrum(g, f_lo, f_hi)
        smooth = smooth_trace(avg_dbm)
        channels = channel_table(g, band)
        best = None
        usable = [c for c in channels if c["channel"] is not None]
        if len(usable) >= 2:
            pick = min(usable, key=lambda c: (c["risk_index"], c["avg_utilization_pct"] or 0))
            best = {"channel": pick["channel"], "frequency_mhz": pick["frequency_mhz"],
                    "risk_index": pick["risk_index"]}
        bands[band] = {
            "freq": [round(float(x), 1) for x in grid],
            "avg_dbm": [round(float(x), 2) for x in avg_dbm],
            "max_dbm": [round(float(x), 2) for x in max_dbm],
            "smooth_dbm": [round(float(x), 2) for x in smooth],
            "estimated_noise_floor_dbm": round(estimate_noise_floor(avg_dbm), 1),
            "measured_noise_floor_dbm": round(float(g["noise_dbm"].mean()), 1),
            "peaks": detect_peaks(grid, smooth),
            "channels": channels,
            "lowest_risk_channel": best,
            "records": int(len(g)),
        }

    counts = {k: int((df["predicted_risk"] == k).sum()) for k in ("Low", "Medium", "High")}
    n = len(df)
    bw_counts = df["bandwidth_mhz"].value_counts().sort_index()
    stats = {
        "rssi_dbm": describe(df["rssi_dbm"]),
        "snr_db": describe(df["snr_db"]),
        "noise_dbm": describe(df["noise_dbm"]),
        "bandwidth_mhz": describe(df["bandwidth_mhz"]),
        "channel_utilization_pct": describe(df["channel_utilization_pct"]),
        "retry_rate_pct": describe(df["retry_rate_pct"]),
        "overlapping_signals": describe(df["overlapping_signals"]),
    }
    summary = {
        "n_records": n,
        "avg_rssi_dbm": stats["rssi_dbm"]["mean"],
        "avg_snr_db": stats["snr_db"]["mean"],
        "min_snr_db": stats["snr_db"]["min"],
        "avg_noise_dbm": stats["noise_dbm"]["mean"],
        "avg_bandwidth_mhz": stats["bandwidth_mhz"]["mean"],
        "avg_utilization_pct": stats["channel_utilization_pct"]["mean"] if stats["channel_utilization_pct"] else None,
        "avg_retry_rate_pct": stats["retry_rate_pct"]["mean"] if stats["retry_rate_pct"] else None,
        "high_risk_pct": round(100.0 * counts["High"] / n, 1),
        "medium_risk_pct": round(100.0 * counts["Medium"] / n, 1),
        "low_risk_pct": round(100.0 * counts["Low"] / n, 1),
        "avg_confidence_pct": round(100.0 * float(df["confidence"].mean()), 1),
    }
    return {
        "summary": summary,
        "stats": stats,
        "risk_counts": counts,
        "snr_quality": snr_quality_counts(df["snr_db"]),
        "histograms": {
            "rssi_dbm": histogram(df["rssi_dbm"]),
            "snr_db": histogram(df["snr_db"]),
            "noise_dbm": histogram(df["noise_dbm"]),
        },
        "bandwidth_usage": {"labels": [f"{int(v)} MHz" for v in bw_counts.index],
                            "counts": [int(c) for c in bw_counts.values]},
        "bands": bands,
        "trend": time_trend(df),
    }


# ---------------------------------------------------------------- IQ capture lab (SIMULATED)

def simulate_iq_capture(sample_rate_mhz: float = 40.0, duration_us: float = 400.0,
                        carrier_offsets_mhz=(-8.0, 3.0), carrier_snr_db=(25.0, 15.0),
                        noise_power_dbm: float = -95.0, seed: int | None = 7):
    """Create a SIMULATED complex baseband capture: tones plus white Gaussian noise.

    Returns (samples, sample_rate_hz). Amplitudes are scaled so that power in dBm
    is consistent with the requested noise power and per-carrier SNR.
    """
    rng = np.random.default_rng(seed)
    fs = sample_rate_mhz * 1e6
    n = int(round(fs * duration_us * 1e-6))
    t = np.arange(n) / fs
    noise_mw = 10 ** (noise_power_dbm / 10)
    sigma = np.sqrt(noise_mw / 2.0)  # per I/Q component
    x = sigma * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    for off, snr in zip(carrier_offsets_mhz, carrier_snr_db):
        amp = np.sqrt(noise_mw * 10 ** (snr / 10))
        phase = rng.uniform(0, 2 * np.pi)
        x += amp * np.exp(1j * (2 * np.pi * off * 1e6 * t + phase))
    return x, fs


def welch_psd(x: np.ndarray, fs: float, nperseg: int = 256):
    """Two-sided Welch PSD (dBm per bin-normalised), frequency axis in MHz."""
    nperseg = int(min(nperseg, len(x)))
    f, pxx = signal.welch(x, fs=fs, nperseg=nperseg, return_onesided=False,
                          window="hann", scaling="density")
    order = np.argsort(f)
    f, pxx = f[order], pxx[order]
    return f / 1e6, mw_to_dbm(pxx * (fs / nperseg))  # density -> power per bin (mW)


def occupied_bandwidth(freq_mhz: np.ndarray, psd_dbm: np.ndarray, fraction: float = 0.99) -> float:
    """Width (MHz) that contains `fraction` of the total power, using cumulative sums."""
    power = dbm_to_mw(psd_dbm)
    cum = np.cumsum(power) / power.sum()
    lo = freq_mhz[np.searchsorted(cum, (1 - fraction) / 2)]
    hi = freq_mhz[min(np.searchsorted(cum, 1 - (1 - fraction) / 2), len(freq_mhz) - 1)]
    return float(hi - lo)


def analyse_iq(params: dict) -> dict:
    """Simulate an IQ capture and analyse it; JSON-friendly output."""
    x, fs = simulate_iq_capture(**params)
    f_mhz, psd_dbm = welch_psd(x, fs)
    smooth = smooth_trace(psd_dbm, window=5)
    floor = estimate_noise_floor(psd_dbm)
    peaks = detect_peaks(f_mhz, smooth, min_prominence_db=8.0)
    # Carrier SNR over the whole capture bandwidth: integrate the bins around each peak,
    # remove the noise inside them, and compare with total noise power across all bins.
    power = dbm_to_mw(psd_dbm)
    noise_bin = float(np.median(power))
    n_bins = len(power)
    for p in peaks:
        centre = int(np.argmin(np.abs(f_mhz - p["frequency_mhz"])))
        lo, hi = max(0, centre - 3), min(n_bins, centre + 4)
        carrier = max(float(power[lo:hi].sum()) - noise_bin * (hi - lo), 1e-18)
        p["snr_db"] = round(float(10 * np.log10(carrier / (noise_bin * n_bins))), 1)
    total_dbm = float(mw_to_dbm(np.sum(np.abs(x) ** 2) / len(x)))
    return {
        "freq_mhz": [round(float(v), 3) for v in f_mhz],
        "psd_dbm": [round(float(v), 2) for v in psd_dbm],
        "smooth_dbm": [round(float(v), 2) for v in smooth],
        "noise_floor_dbm": round(floor, 1),
        "peaks": peaks,
        "occupied_bandwidth_mhz": round(occupied_bandwidth(f_mhz, psd_dbm), 2),
        "total_power_dbm": round(total_dbm, 1),
        "n_samples": int(len(x)),
        "sample_rate_mhz": fs / 1e6,
        "simulated": True,
    }
