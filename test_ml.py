import joblib
import pytest
from pathlib import Path

from spectrum import ml
from spectrum.data_generator import generate_dataset

MODEL = Path(__file__).resolve().parent.parent / "models" / "spectrum_rf.joblib"


@pytest.fixture(scope="module")
def bundle():
    return joblib.load(MODEL)


def test_shipped_model_metrics_are_reasonable(bundle):
    m = bundle["metrics"]
    assert m["accuracy"] > 0.7 and m["f1_macro"] > 0.7
    assert len(m["confusion_matrix"]) == 3 and sum(map(sum, m["confusion_matrix"])) == m["n_test"]


def test_predictions_are_valid_probabilities(bundle):
    df = generate_dataset(200, "congested_2g", 9).drop(columns=["interference_level"])
    out = ml.predict_frame(df, bundle)
    assert set(out["predicted_risk"]) <= set(ml.CLASSES)
    assert ((out[["p_low", "p_medium", "p_high"]].sum(axis=1) - 1).abs() < 1e-6).all()
    assert out["confidence"].between(0, 1).all()


def test_clean_link_is_low_and_severe_is_high(bundle):
    clean = ml.explain_single(dict(frequency_mhz=5180, rssi_dbm=-48, noise_dbm=-96, bandwidth_mhz=40,
                                   channel_utilization_pct=12, overlapping_signals=1, retry_rate_pct=3), bundle)
    severe = ml.explain_single(dict(frequency_mhz=2412, rssi_dbm=-80, noise_dbm=-82, bandwidth_mhz=40,
                                    channel_utilization_pct=88, overlapping_signals=11, retry_rate_pct=38), bundle)
    assert clean["predicted_risk"] == "Low" and severe["predicted_risk"] == "High"
    assert len(severe["contributions"]) == len(ml.FEATURES)


def test_missing_optional_features_are_imputed(bundle):
    r = ml.explain_single(dict(frequency_mhz=2437, rssi_dbm=-60, noise_dbm=-92, bandwidth_mhz=20), bundle)
    assert any(c["imputed"] for c in r["contributions"])


def test_training_requires_all_classes():
    df = generate_dataset(300, "clean_5g", 1)
    df["interference_level"] = "Low"
    with pytest.raises(ml.ModelError):
        ml.train_model(df, "test")


def test_training_small_dataset_produces_metrics():
    b = ml.train_model(generate_dataset(900, "mixed_interference", 3), "unit test")
    assert 0.5 < b["metrics"]["accuracy"] <= 1.0
    assert set(b["importances"]["impurity"]) == set(ml.FEATURES)
