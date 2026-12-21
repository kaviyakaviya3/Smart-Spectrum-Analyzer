"""Business logic shared by the API and page routes (datasets, analyses, alerts)."""
from __future__ import annotations

import json

import pandas as pd
from flask import current_app

from . import ml, signal_processing as sp
from .db import execute, get_db, query_all, query_one

RECORD_DB_COLUMNS = ["timestamp", "frequency_mhz", "rssi_dbm", "noise_dbm", "bandwidth_mhz",
                     "channel_utilization_pct", "overlapping_signals", "retry_rate_pct",
                     "interference_level"]

# Metrics that alert rules can watch (key -> label).
RULE_METRICS = {
    "high_risk_pct": "High-risk share (%)",
    "avg_snr_db": "Average SNR (dB)",
    "min_snr_db": "Minimum SNR (dB)",
    "avg_rssi_dbm": "Average RSSI (dBm)",
    "avg_noise_dbm": "Average noise floor (dBm)",
    "avg_utilization_pct": "Average channel utilization (%)",
    "avg_retry_rate_pct": "Average retry rate (%)",
}

DEFAULT_RULES = [
    ("High-risk share above 30%", "high_risk_pct", ">", 30.0, "warning"),
    ("Average SNR below 15 dB", "avg_snr_db", "<", 15.0, "critical"),
    ("Noise floor above -85 dBm", "avg_noise_dbm", ">", -85.0, "warning"),
]


def get_bundle() -> dict:
    return ml.ensure_model(current_app.config["MODEL_PATH"], current_app.config["TRAINING_DATA_PATH"])


# ---------------------------------------------------------------- datasets

def _none_if_nan(v):
    return None if pd.isna(v) else v


def create_dataset(user_id, name, df: pd.DataFrame, source, is_simulated, scenario=None,
                   description=None, filename=None, warnings=None) -> int:
    """Insert a dataset and its records in one transaction."""
    db = get_db()
    has_labels = int(df["interference_level"].notna().any())
    cur = db.execute(
        "INSERT INTO datasets (user_id, name, description, source, is_simulated, scenario, "
        "original_filename, row_count, has_labels, warnings) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (user_id, name, description, source, int(is_simulated), scenario, filename,
         len(df), has_labels, json.dumps(warnings or [])))
    dataset_id = cur.lastrowid
    rows = [(dataset_id,) + tuple(_none_if_nan(v) for v in rec)
            for rec in df[RECORD_DB_COLUMNS].itertuples(index=False, name=None)]
    db.executemany(
        "INSERT INTO signal_records (dataset_id, timestamp, frequency_mhz, rssi_dbm, noise_dbm, "
        "bandwidth_mhz, channel_utilization_pct, overlapping_signals, retry_rate_pct, "
        "interference_level) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()
    return dataset_id


def get_dataset(dataset_id, user_id):
    """Return a dataset row owned by user_id, or None."""
    return query_one("SELECT * FROM datasets WHERE id = ? AND user_id = ?", (dataset_id, user_id))


def dataset_dict(row) -> dict:
    d = dict(row)
    d["is_simulated"] = bool(d["is_simulated"])
    d["has_labels"] = bool(d["has_labels"])
    d["warnings"] = json.loads(d.get("warnings") or "[]")
    return d


def load_records(dataset_id) -> pd.DataFrame:
    rows = query_all(
        "SELECT id AS record_id, timestamp, frequency_mhz, rssi_dbm, noise_dbm, bandwidth_mhz, "
        "channel_utilization_pct, overlapping_signals, retry_rate_pct, interference_level "
        "FROM signal_records WHERE dataset_id = ? ORDER BY id", (dataset_id,))
    return pd.DataFrame([dict(r) for r in rows],
                        columns=["record_id", "timestamp", "frequency_mhz", "rssi_dbm", "noise_dbm",
                                 "bandwidth_mhz", "channel_utilization_pct", "overlapping_signals",
                                 "retry_rate_pct", "interference_level"])


# ---------------------------------------------------------------- alerts

def create_default_rules(user_id) -> None:
    db = get_db()
    db.executemany(
        "INSERT INTO alert_rules (user_id, name, metric, operator, threshold, severity) VALUES (?,?,?,?,?,?)",
        [(user_id,) + r for r in DEFAULT_RULES])
    db.commit()


def create_alert(user_id, severity, category, title, message, source_type=None, source_id=None) -> int:
    return execute(
        "INSERT INTO alerts (user_id, severity, category, title, message, source_type, source_id) "
        "VALUES (?,?,?,?,?,?,?)", (user_id, severity, category, title, message, source_type, source_id))


_OPS = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}


def evaluate_rules(user_id, summary: dict, analysis_id: int, analysis_name: str) -> list[dict]:
    """Apply the user's enabled rules to an analysis summary and raise alerts."""
    triggered = []
    for rule in query_all("SELECT * FROM alert_rules WHERE user_id = ? AND enabled = 1", (user_id,)):
        value = summary.get(rule["metric"])
        if value is None:
            continue
        if _OPS[rule["operator"]](value, rule["threshold"]):
            msg = (f"{RULE_METRICS.get(rule['metric'], rule['metric'])} = {value} "
                   f"({rule['operator']} {rule['threshold']:g}) in analysis '{analysis_name}'.")
            alert_id = create_alert(user_id, rule["severity"], "rule", f"Rule triggered: {rule['name']}",
                                    msg, "analysis", analysis_id)
            triggered.append({"alert_id": alert_id, "rule": rule["name"], "severity": rule["severity"],
                              "message": msg})
    return triggered


# ---------------------------------------------------------------- analysis

def run_analysis(user_id: int, dataset_row, name: str) -> dict:
    """Predict risk for every record, run signal processing, store everything, raise alerts."""
    df = load_records(dataset_row["id"])
    if df.empty:
        raise ValueError("The dataset has no records.")
    bundle = get_bundle()
    scored = ml.predict_frame(df, bundle)
    result = sp.analyse_records(scored)
    summary = result["summary"]

    result["meta"] = {
        "name": name,
        "dataset_id": dataset_row["id"],
        "dataset_name": dataset_row["name"],
        "is_simulated": bool(dataset_row["is_simulated"]),
        "model_trained_at": bundle["trained_at"],
        "model_accuracy": bundle["metrics"]["accuracy"],
        "model_features": ml.FEATURES,
        "global_importance": bundle["importances"]["impurity"],
    }
    # If the dataset carries ground-truth labels, report agreement with the model.
    if scored["interference_level"].notna().any():
        lab = scored.dropna(subset=["interference_level"])
        result["label_agreement"] = {
            "labelled_rows": int(len(lab)),
            "agreement_pct": round(100.0 * float((lab["interference_level"] == lab["predicted_risk"]).mean()), 1),
        }

    db = get_db()
    cur = db.execute(
        "INSERT INTO analyses (user_id, dataset_id, name, dataset_name, is_simulated, n_records, "
        "high_risk_pct, avg_snr_db, summary_json, result_json, model_trained_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, dataset_row["id"], name, dataset_row["name"], int(dataset_row["is_simulated"]),
         summary["n_records"], summary["high_risk_pct"], summary["avg_snr_db"], json.dumps(summary),
         json.dumps(result), bundle["trained_at"]))
    analysis_id = cur.lastrowid
    cols = ["record_id", "timestamp", "frequency_mhz", "rssi_dbm", "noise_dbm", "snr_db", "bandwidth_mhz",
            "channel_utilization_pct", "overlapping_signals", "retry_rate_pct", "predicted_risk",
            "confidence", "p_low", "p_medium", "p_high"]
    rows = [(analysis_id,) + tuple(_none_if_nan(v) for v in rec)
            for rec in scored[cols].itertuples(index=False, name=None)]
    db.executemany(
        "INSERT INTO analysis_results (analysis_id, " + ", ".join(cols) + ") VALUES (?," + ",".join("?" * len(cols)) + ")",
        rows)
    db.commit()

    triggered = evaluate_rules(user_id, summary, analysis_id, name)
    result["alerts_triggered"] = triggered
    db.execute("UPDATE analyses SET result_json = ? WHERE id = ?", (json.dumps(result), analysis_id))
    db.commit()
    result["analysis_id"] = analysis_id
    return result
