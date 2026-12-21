"""Random Forest interference-risk model: training, evaluation, prediction, explanation.

The shipped model is trained on SIMULATED data (see data_generator.py). Its metrics
describe how well it recovers the simulation's labelling rule, not real-world
accuracy. Retrain on your own labelled measurements for real use.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split

from .signal_processing import snr_db

CLASSES = ["Low", "Medium", "High"]
FEATURES = ["frequency_mhz", "rssi_dbm", "noise_dbm", "snr_db", "bandwidth_mhz",
            "channel_utilization_pct", "overlapping_signals", "retry_rate_pct"]
FEATURE_LABELS = {
    "frequency_mhz": "Frequency (MHz)", "rssi_dbm": "RSSI (dBm)", "noise_dbm": "Noise floor (dBm)",
    "snr_db": "SNR (dB)", "bandwidth_mhz": "Bandwidth (MHz)",
    "channel_utilization_pct": "Channel utilization (%)", "overlapping_signals": "Overlapping signals",
    "retry_rate_pct": "Retry rate (%)",
}

_lock = threading.Lock()
_cache: dict = {"path": None, "bundle": None}


class ModelError(RuntimeError):
    pass


def add_snr(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["snr_db"] = snr_db(df["rssi_dbm"], df["noise_dbm"])
    for col in FEATURES:  # optional inputs may be absent: keep them as NaN so they get imputed
        if col not in df.columns:
            df[col] = np.nan
    return df


def _risk_index(proba: np.ndarray) -> np.ndarray:
    """0-100 risk index: Medium counts half, High counts fully."""
    return 100.0 * (0.5 * proba[:, 1] + proba[:, 2])


# ---------------------------------------------------------------- training

def train_model(df: pd.DataFrame, source_label: str, seed: int = 42) -> dict:
    """Train a Random Forest on a labelled DataFrame and return the model bundle."""
    if "interference_level" not in df.columns:
        raise ModelError("Training data needs an 'interference_level' column.")
    data = add_snr(df.dropna(subset=["interference_level"]))
    counts = data["interference_level"].value_counts()
    for cls in CLASSES:
        if counts.get(cls, 0) < 10:
            raise ModelError(
                f"Training needs at least 10 labelled rows for each class; '{cls}' has {int(counts.get(cls, 0))}.")

    medians = {f: float(data[f].median()) for f in FEATURES}
    X = data[FEATURES].fillna(pd.Series(medians))
    y = data["interference_level"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=seed, stratify=y)
    model = RandomForestClassifier(n_estimators=150, max_depth=12, min_samples_leaf=8,
                                   class_weight="balanced", random_state=seed, n_jobs=1)
    model.fit(X_train, y_train)

    pred = model.predict(X_test)
    prec, rec, f1, support = precision_recall_fscore_support(
        y_test, pred, labels=CLASSES, zero_division=0)
    macro = precision_recall_fscore_support(y_test, pred, labels=CLASSES, average="macro", zero_division=0)
    cm = confusion_matrix(y_test, pred, labels=CLASSES)
    cv = cross_val_score(
        RandomForestClassifier(n_estimators=80, max_depth=12, min_samples_leaf=8,
                               class_weight="balanced", random_state=seed, n_jobs=1),
        X_train, y_train, cv=StratifiedKFold(5, shuffle=True, random_state=seed), scoring="accuracy")
    perm = permutation_importance(model, X_test, y_test, n_repeats=5, random_state=seed, n_jobs=1)

    metrics = {
        "accuracy": round(float(accuracy_score(y_test, pred)), 4),
        "precision_macro": round(float(macro[0]), 4),
        "recall_macro": round(float(macro[1]), 4),
        "f1_macro": round(float(macro[2]), 4),
        "per_class": {c: {"precision": round(float(prec[i]), 4), "recall": round(float(rec[i]), 4),
                          "f1": round(float(f1[i]), 4), "support": int(support[i])}
                      for i, c in enumerate(CLASSES)},
        "confusion_matrix": cm.tolist(),
        "classes": CLASSES,
        "cv_accuracy_mean": round(float(cv.mean()), 4),
        "cv_accuracy_std": round(float(cv.std()), 4),
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
    }
    importances = {
        "impurity": {f: round(float(v), 4) for f, v in zip(FEATURES, model.feature_importances_)},
        "permutation": {f: round(float(v), 4) for f, v in zip(FEATURES, perm.importances_mean)},
    }
    return {
        "model": model, "features": FEATURES, "classes": list(model.classes_),
        "medians": medians, "metrics": metrics, "importances": importances,
        "training_source": source_label, "n_samples": int(len(data)),
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "sklearn_version": sklearn.__version__,
        "label_distribution": {c: int(counts.get(c, 0)) for c in CLASSES},
    }


def save_bundle(bundle: dict, path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, path, compress=3)
    with _lock:
        _cache["path"], _cache["bundle"] = str(path), bundle


def load_bundle(path: str) -> dict:
    """Load the saved model (cached). Raises ModelError when unusable."""
    with _lock:
        if _cache["bundle"] is not None and _cache["path"] == str(path):
            return _cache["bundle"]
    try:
        bundle = joblib.load(path)
    except Exception as exc:  # corrupt / missing / incompatible pickle
        raise ModelError(f"Could not load model: {exc}")
    if bundle.get("sklearn_version") != sklearn.__version__ or bundle.get("features") != FEATURES:
        raise ModelError("Saved model was built with a different scikit-learn version or feature set.")
    with _lock:
        _cache["path"], _cache["bundle"] = str(path), bundle
    return bundle


def ensure_model(model_path: str, training_csv: str) -> dict:
    """Return a usable model, retraining from the bundled simulated dataset if needed."""
    try:
        return load_bundle(model_path)
    except ModelError:
        from .data_generator import generate_dataset
        if Path(training_csv).exists():
            df = pd.read_csv(training_csv)
        else:
            df = generate_dataset(6000, "mixed_interference", 42)
        bundle = train_model(df, "Simulated training dataset (auto-rebuilt)")
        save_bundle(bundle, model_path)
        return bundle


# ---------------------------------------------------------------- prediction

def prepare_features(df: pd.DataFrame, bundle: dict) -> pd.DataFrame:
    df = add_snr(df)
    return df[FEATURES].astype(float).fillna(pd.Series(bundle["medians"]))


def predict_frame(df: pd.DataFrame, bundle: dict) -> pd.DataFrame:
    """Predict risk for every row. Adds snr_db, predicted_risk, confidence, p_* and risk_index."""
    out = add_snr(df)
    X = prepare_features(df, bundle)
    proba = bundle["model"].predict_proba(X)
    # Reorder probability columns to Low / Medium / High.
    order = [list(bundle["classes"]).index(c) for c in CLASSES]
    proba = proba[:, order]
    idx = proba.argmax(axis=1)
    out["predicted_risk"] = [CLASSES[i] for i in idx]
    out["confidence"] = proba.max(axis=1)
    out["p_low"], out["p_medium"], out["p_high"] = proba[:, 0], proba[:, 1], proba[:, 2]
    out["risk_index"] = _risk_index(proba)
    return out


def explain_single(row: dict, bundle: dict) -> dict:
    """Prediction for one record with an approximate local explanation.

    For each feature we replace its value with the training median and measure how
    the predicted class probability changes. A positive contribution means the
    feature's actual value pushes toward the predicted class.
    """
    frame = pd.DataFrame([row])
    res = predict_frame(frame, bundle).iloc[0]
    predicted = res["predicted_risk"]
    cls_idx = CLASSES.index(predicted)
    X = prepare_features(frame, bundle)
    base_p = float(res[["p_low", "p_medium", "p_high"]].to_numpy(dtype=float)[cls_idx])
    order = [list(bundle["classes"]).index(c) for c in CLASSES]

    contributions = []
    for f in FEATURES:
        alt = X.copy()
        alt[f] = bundle["medians"][f]
        p_alt = bundle["model"].predict_proba(alt)[0][order][cls_idx]
        contributions.append({
            "feature": f, "label": FEATURE_LABELS[f], "value": round(float(X[f].iloc[0]), 2),
            "median": round(bundle["medians"][f], 2),
            "contribution": round(base_p - float(p_alt), 4),
            "imputed": bool(pd.isna(add_snr(frame)[f].iloc[0])),
        })
    contributions.sort(key=lambda c: abs(c["contribution"]), reverse=True)
    return {
        "predicted_risk": predicted,
        "confidence": round(float(res["confidence"]), 4),
        "probabilities": {"Low": round(float(res["p_low"]), 4), "Medium": round(float(res["p_medium"]), 4),
                          "High": round(float(res["p_high"]), 4)},
        "risk_index": round(float(res["risk_index"]), 1),
        "snr_db": round(float(res["snr_db"]), 1),
        "contributions": contributions,
        "global_importance": bundle["importances"]["impurity"],
    }
