import numpy as np
import pandas as pd

from spectrum import signal_processing as sp
from spectrum.data_generator import generate_dataset


def test_unit_conversions_roundtrip():
    assert sp.mw_to_dbm(sp.dbm_to_mw(-42.5)) == np.float64(-42.5) or abs(sp.mw_to_dbm(sp.dbm_to_mw(-42.5)) + 42.5) < 1e-9
    assert abs(float(sp.dbm_to_mw(0)) - 1.0) < 1e-12


def test_snr_is_rssi_minus_noise():
    assert sp.snr_db(-60, -90) == 30


def test_band_and_channel_mapping():
    assert sp.band_of(2437) == "2.4 GHz" and sp.band_of(5180) == "5 GHz" and sp.band_of(6000) == "6 GHz"
    assert sp.channel_number(2437, "2.4 GHz") == 6
    assert sp.channel_number(5180, "5 GHz") == 36


def test_peak_detection_finds_known_signal():
    df = pd.DataFrame({"frequency_mhz": [2437.0] * 5, "bandwidth_mhz": [20.0] * 5,
                       "rssi_dbm": [-50.0] * 5, "noise_dbm": [-95.0] * 5})
    grid, avg, mx = sp.build_spectrum(df, 2400, 2480)
    peaks = sp.detect_peaks(grid, sp.smooth_trace(avg))
    assert peaks and abs(peaks[0]["frequency_mhz"] - 2437) < 12
    assert peaks[0]["level_dbm"] > -55
    assert sp.estimate_noise_floor(avg) < -85


def test_iq_lab_recovers_requested_snr():
    r = sp.analyse_iq(dict(sample_rate_mhz=40, duration_us=400, carrier_offsets_mhz=(-8, 3),
                           carrier_snr_db=(25, 15), noise_power_dbm=-95, seed=3))
    found = {round(p["frequency_mhz"]): p["snr_db"] for p in r["peaks"]}
    assert abs(found[-8] - 25) < 1.5 and abs(found[3] - 15) < 1.5
    assert r["simulated"] is True


def test_snr_quality_buckets_sum_to_total():
    s = pd.Series([45, 30, 20, 5, 12])
    q = sp.snr_quality_counts(s)
    assert sum(q.values()) == 5


def test_analyse_records_structure():
    from spectrum import ml
    from spectrum.services import get_bundle  # noqa: F401  (import check)
    import joblib
    from pathlib import Path
    bundle = joblib.load(Path(__file__).resolve().parent.parent / "models" / "spectrum_rf.joblib")
    df = generate_dataset(400, "balanced", 5)
    scored = ml.predict_frame(df.drop(columns=["interference_level"]), bundle)
    out = sp.analyse_records(scored)
    assert set(out["risk_counts"]) == {"Low", "Medium", "High"}
    assert sum(out["risk_counts"].values()) == 400
    assert "2.4 GHz" in out["bands"] and "5 GHz" in out["bands"]
