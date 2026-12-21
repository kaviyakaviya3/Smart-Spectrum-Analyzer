"""JSON API used by the frontend. Every route requires login and only touches the caller's data."""
from __future__ import annotations

import io
import json

import pandas as pd
from flask import Blueprint, Response, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from . import ml, signal_processing as sp
from .auth import login_required, validate_password
from .data_generator import SAMPLE_FILES, SCENARIOS, generate_dataset
from .db import execute, get_db, query_all, query_one
from .services import (RULE_METRICS, create_alert, create_dataset, dataset_dict, get_bundle, get_dataset,
                       run_analysis)
from .validation import ValidationError, csv_safe, parse_and_validate

bp = Blueprint("api", __name__, url_prefix="/api")


class ApiError(Exception):
    def __init__(self, message, status=400, field=None, details=None):
        super().__init__(message)
        self.message, self.status, self.field, self.details = message, status, field, details


@bp.errorhandler(ApiError)
def handle_api_error(err: ApiError):
    body = {"error": err.message}
    if err.field:
        body["field"] = err.field
    if err.details:
        body["details"] = err.details
    return jsonify(body), err.status


@bp.before_request
@login_required
def _require_login():
    return None


# ---------------------------------------------------------------- input helpers

def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Send a JSON object in the request body.")
    return data


def num(data: dict, key: str, lo: float, hi: float, label: str, required=True, integer=False):
    """Read a bounded number from a JSON dict, raising ApiError with a readable message."""
    raw = data.get(key)
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if required:
            raise ApiError(f"{label} is required.", field=key)
        return None
    if isinstance(raw, bool):
        raise ApiError(f"{label} must be a number.", field=key)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ApiError(f"{label} must be a number.", field=key)
    if value != value or value in (float("inf"), float("-inf")):
        raise ApiError(f"{label} must be a finite number.", field=key)
    if not lo <= value <= hi:
        raise ApiError(f"{label} must be between {lo:g} and {hi:g}.", field=key)
    return int(round(value)) if integer else value


def clean_name(raw, default: str, limit: int = 80) -> str:
    name = (raw or "").strip() if isinstance(raw, str) else ""
    return (name or default)[:limit]


# ---------------------------------------------------------------- datasets

@bp.get("/datasets")
def list_datasets():
    rows = query_all("SELECT * FROM datasets WHERE user_id = ? ORDER BY id DESC", (g.user["id"],))
    return jsonify({"datasets": [dataset_dict(r) for r in rows]})


@bp.get("/datasets/meta")
def dataset_meta():
    """Scenarios and sample files available for generation / loading."""
    return jsonify({
        "scenarios": [{"key": k, "label": v["label"], "description": v["description"]} for k, v in SCENARIOS.items()],
        "samples": [{"key": k, "filename": v[0], "rows": v[2], "labelled": v[4], "description": v[5]}
                    for k, v in SAMPLE_FILES.items()],
        "max_rows": current_app.config["MAX_DATASET_ROWS"],
        "max_generated_rows": current_app.config["MAX_GENERATED_ROWS"],
    })


@bp.post("/datasets/upload")
def upload_dataset():
    file = request.files.get("file")
    if file is None or not file.filename:
        raise ApiError("Choose a CSV file to upload.", field="file")
    if not file.filename.lower().endswith(".csv"):
        raise ApiError("Only .csv files are supported.", field="file")
    raw = file.read()
    try:
        df, report = parse_and_validate(raw, current_app.config["MAX_DATASET_ROWS"])
    except ValidationError as exc:
        raise ApiError("The file did not pass validation.", field="file", details=exc.messages)
    name = clean_name(request.form.get("name"), file.filename.rsplit(".", 1)[0])
    notes = report["errors"] + report["warnings"]
    dataset_id = create_dataset(
        g.user["id"], name, df, "uploaded", report["declared_simulated"],
        description=clean_name(request.form.get("description"), "", 300) or None,
        filename=file.filename[:120], warnings=notes)
    return jsonify({"id": dataset_id, "report": report, "message": f"Imported {report['rows_valid']:,} rows."}), 201


@bp.post("/datasets/generate")
def generate_dataset_route():
    data = json_body()
    scenario = data.get("scenario", "balanced")
    if scenario not in SCENARIOS:
        raise ApiError("Choose a valid scenario.", field="scenario")
    limit = current_app.config["MAX_GENERATED_ROWS"]
    rows = num(data, "rows", 50, limit, "Number of rows", integer=True)
    seed = num(data, "seed", 0, 2**31 - 1, "Seed", required=False, integer=True)
    with_labels = bool(data.get("with_labels", True))
    df = generate_dataset(rows, scenario, seed, with_labels)
    label = SCENARIOS[scenario]["label"]
    name = clean_name(data.get("name"), f"Simulated: {label} ({rows} rows)")
    dataset_id = create_dataset(
        g.user["id"], name, df, "generated", True, scenario=scenario,
        description="Simulated data from the built-in generator. Not a real-world measurement.")
    return jsonify({"id": dataset_id, "message": f"Generated {rows:,} simulated rows."}), 201


@bp.post("/datasets/load-sample")
def load_sample():
    key = json_body().get("sample")
    if key not in SAMPLE_FILES:
        raise ApiError("Choose a valid sample dataset.", field="sample")
    fname, _scenario, _rows, _seed, _labels, desc = SAMPLE_FILES[key]
    path = current_app.config["TRAINING_DATA_PATH"].rsplit("training_dataset_simulated.csv", 1)[0] + fname
    try:
        with open(path, "rb") as fh:
            df, report = parse_and_validate(fh.read(), current_app.config["MAX_DATASET_ROWS"])
    except (OSError, ValidationError):
        raise ApiError("The sample file is missing. Run scripts/generate_dataset.py to recreate it.", status=500)
    dataset_id = create_dataset(
        g.user["id"], f"Sample: {fname}", df, "sample", True, scenario=key,
        description=desc + " Simulated data.", filename=fname)
    return jsonify({"id": dataset_id, "message": f"Loaded {len(df):,} simulated rows from {fname}."}), 201


@bp.delete("/datasets/<int:dataset_id>")
def delete_dataset(dataset_id):
    if get_dataset(dataset_id, g.user["id"]) is None:
        raise ApiError("Dataset not found.", 404)
    execute("DELETE FROM datasets WHERE id = ? AND user_id = ?", (dataset_id, g.user["id"]))
    return jsonify({"message": "Dataset deleted. Saved analyses of it are kept in your history."})


# ---------------------------------------------------------------- analysis

@bp.post("/analysis/run")
def analysis_run():
    data = json_body()
    dataset_id = num(data, "dataset_id", 1, 2**31 - 1, "Dataset", integer=True)
    dataset = get_dataset(dataset_id, g.user["id"])
    if dataset is None:
        raise ApiError("Dataset not found.", 404, field="dataset_id")
    name = clean_name(data.get("name"), f"Analysis of {dataset['name']}")
    try:
        result = run_analysis(g.user["id"], dataset, name)
    except (ValueError, ml.ModelError) as exc:
        raise ApiError(str(exc), 422)
    return jsonify(result), 201


@bp.get("/analysis/<int:analysis_id>")
def analysis_get(analysis_id):
    row = query_one("SELECT * FROM analyses WHERE id = ? AND user_id = ?", (analysis_id, g.user["id"]))
    if row is None:
        raise ApiError("Analysis not found.", 404)
    result = json.loads(row["result_json"])
    result["analysis_id"] = row["id"]
    result["created_at"] = row["created_at"]
    return jsonify(result)


@bp.delete("/analysis/<int:analysis_id>")
def analysis_delete(analysis_id):
    if query_one("SELECT id FROM analyses WHERE id = ? AND user_id = ?", (analysis_id, g.user["id"])) is None:
        raise ApiError("Analysis not found.", 404)
    execute("DELETE FROM analyses WHERE id = ? AND user_id = ?", (analysis_id, g.user["id"]))
    return jsonify({"message": "Analysis deleted."})


@bp.get("/history")
def history():
    rows = query_all(
        "SELECT id, name, dataset_name, is_simulated, n_records, high_risk_pct, avg_snr_db, created_at "
        "FROM analyses WHERE user_id = ? ORDER BY id DESC", (g.user["id"],))
    return jsonify({"analyses": [dict(r, is_simulated=bool(r["is_simulated"])) for r in rows]})


def _csv_response(df: pd.DataFrame, filename: str) -> Response:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@bp.get("/analysis/<int:analysis_id>/export/records.csv")
def export_records(analysis_id):
    row = query_one("SELECT * FROM analyses WHERE id = ? AND user_id = ?", (analysis_id, g.user["id"]))
    if row is None:
        raise ApiError("Analysis not found.", 404)
    rows = query_all(
        "SELECT record_id, timestamp, frequency_mhz, rssi_dbm, noise_dbm, snr_db, bandwidth_mhz, "
        "channel_utilization_pct, overlapping_signals, retry_rate_pct, predicted_risk, confidence, "
        "p_low, p_medium, p_high FROM analysis_results WHERE analysis_id = ? ORDER BY id", (analysis_id,))
    df = pd.DataFrame([dict(r) for r in rows])
    df["data_source"] = "simulated" if row["is_simulated"] else "user_supplied"
    df = df.round({"snr_db": 2, "confidence": 4, "p_low": 4, "p_medium": 4, "p_high": 4})
    return _csv_response(df, f"analysis_{analysis_id}_records.csv")


@bp.get("/analysis/<int:analysis_id>/export/summary.csv")
def export_summary(analysis_id):
    row = query_one("SELECT * FROM analyses WHERE id = ? AND user_id = ?", (analysis_id, g.user["id"]))
    if row is None:
        raise ApiError("Analysis not found.", 404)
    result = json.loads(row["result_json"])
    items = [("report", "Smart Spectrum Analyzer analysis summary"),
             ("analysis_name", csv_safe(row["name"])), ("dataset_name", csv_safe(row["dataset_name"])),
             ("created_at_utc", row["created_at"]),
             ("data_origin", "SIMULATED data (generated by this application)" if row["is_simulated"]
              else "User-supplied data (not verified by this application)"),
             ("model_trained_at", row["model_trained_at"])]
    items += [(k, v) for k, v in result["summary"].items()]
    for metric, s in result["stats"].items():
        if s:
            items += [(f"{metric}_{k}", v) for k, v in s.items()]
    items += [(f"risk_count_{k}", v) for k, v in result["risk_counts"].items()]
    for band, b in result["bands"].items():
        items.append((f"{band}_estimated_noise_floor_dbm", b["estimated_noise_floor_dbm"]))
        if b["lowest_risk_channel"]:
            items.append((f"{band}_lowest_risk_channel", b["lowest_risk_channel"]["channel"]))
    return _csv_response(pd.DataFrame(items, columns=["metric", "value"]), f"analysis_{analysis_id}_summary.csv")


@bp.get("/history/export.csv")
def export_history():
    rows = query_all(
        "SELECT id AS analysis_id, name, dataset_name, CASE is_simulated WHEN 1 THEN 'simulated' ELSE 'user_supplied' END "
        "AS data_origin, n_records, high_risk_pct, avg_snr_db, created_at "
        "FROM analyses WHERE user_id = ? ORDER BY id DESC", (g.user["id"],))
    df = pd.DataFrame([dict(r) for r in rows],
                      columns=["analysis_id", "name", "dataset_name", "data_origin", "n_records",
                               "high_risk_pct", "avg_snr_db", "created_at"])
    df["name"] = df["name"].map(csv_safe)
    df["dataset_name"] = df["dataset_name"].map(csv_safe)
    return _csv_response(df, "analysis_history.csv")


# ---------------------------------------------------------------- single prediction

@bp.post("/predict")
def predict():
    data = json_body()
    row = {
        "frequency_mhz": num(data, "frequency_mhz", 300, 7200, "Frequency"),
        "rssi_dbm": num(data, "rssi_dbm", -120, 0, "RSSI"),
        "noise_dbm": num(data, "noise_dbm", -130, -40, "Noise floor"),
        "bandwidth_mhz": num(data, "bandwidth_mhz", 1, 320, "Bandwidth"),
        "channel_utilization_pct": num(data, "channel_utilization_pct", 0, 100, "Channel utilization", False),
        "overlapping_signals": num(data, "overlapping_signals", 0, 100, "Overlapping signals", False),
        "retry_rate_pct": num(data, "retry_rate_pct", 0, 100, "Retry rate", False),
    }
    try:
        result = ml.explain_single(row, get_bundle())
    except ml.ModelError as exc:
        raise ApiError(str(exc), 503)
    result["inputs"] = row
    result["band"] = sp.band_of(row["frequency_mhz"])
    pred_id = execute(
        "INSERT INTO predictions (user_id, inputs_json, predicted_risk, confidence, probabilities_json, "
        "explanation_json) VALUES (?,?,?,?,?,?)",
        (g.user["id"], json.dumps(row), result["predicted_risk"], result["confidence"],
         json.dumps(result["probabilities"]), json.dumps(result["contributions"])))
    result["prediction_id"] = pred_id
    if result["predicted_risk"] == "High" and data.get("create_alert", True):
        severity = "critical" if result["risk_index"] >= 80 else "warning"
        top = result["contributions"][0]["label"]
        result["alert_id"] = create_alert(
            g.user["id"], severity, "prediction",
            f"High interference risk at {row['frequency_mhz']:g} MHz",
            f"Predicted High risk ({result['confidence'] * 100:.0f}% confidence, risk index "
            f"{result['risk_index']}). Strongest factor: {top}.", "prediction", pred_id)
    return jsonify(result), 201


@bp.get("/predictions")
def list_predictions():
    rows = query_all("SELECT * FROM predictions WHERE user_id = ? ORDER BY id DESC LIMIT 100", (g.user["id"],))
    return jsonify({"predictions": [{
        "id": r["id"], "created_at": r["created_at"], "inputs": json.loads(r["inputs_json"]),
        "predicted_risk": r["predicted_risk"], "confidence": r["confidence"],
        "probabilities": json.loads(r["probabilities_json"])} for r in rows]})


@bp.delete("/predictions/<int:pred_id>")
def delete_prediction(pred_id):
    if query_one("SELECT id FROM predictions WHERE id = ? AND user_id = ?", (pred_id, g.user["id"])) is None:
        raise ApiError("Prediction not found.", 404)
    execute("DELETE FROM predictions WHERE id = ? AND user_id = ?", (pred_id, g.user["id"]))
    return jsonify({"message": "Prediction deleted."})


@bp.get("/predictions/export.csv")
def export_predictions():
    rows = query_all("SELECT * FROM predictions WHERE user_id = ? ORDER BY id DESC", (g.user["id"],))
    out = []
    for r in rows:
        inp, pr = json.loads(r["inputs_json"]), json.loads(r["probabilities_json"])
        out.append({"prediction_id": r["id"], "created_at": r["created_at"], **inp,
                    "predicted_risk": r["predicted_risk"], "confidence": r["confidence"],
                    "p_low": pr["Low"], "p_medium": pr["Medium"], "p_high": pr["High"]})
    return _csv_response(pd.DataFrame(out), "prediction_history.csv")


# ---------------------------------------------------------------- model

def _model_payload(bundle):
    runs = query_all("SELECT id, training_source, n_samples, accuracy, precision_macro, recall_macro, "
                     "f1_macro, created_at FROM model_runs ORDER BY id DESC LIMIT 20")
    return {
        "metrics": bundle["metrics"], "importances": bundle["importances"],
        "trained_at": bundle["trained_at"], "training_source": bundle["training_source"],
        "n_samples": bundle["n_samples"], "label_distribution": bundle["label_distribution"],
        "sklearn_version": bundle["sklearn_version"], "features": ml.FEATURES,
        "feature_labels": ml.FEATURE_LABELS, "classes": ml.CLASSES,
        "runs": [dict(r) for r in runs], "can_retrain": bool(g.get("is_admin")),
        "note": "Metrics are measured on a hold-out split of SIMULATED data and do not describe real-world accuracy.",
    }


@bp.get("/model")
def model_info():
    try:
        return jsonify(_model_payload(get_bundle()))
    except ml.ModelError as exc:
        raise ApiError(str(exc), 503)


def record_model_run(bundle, user_id):
    m = bundle["metrics"]
    execute("INSERT INTO model_runs (trained_by, training_source, n_samples, accuracy, precision_macro, "
            "recall_macro, f1_macro, metrics_json, sklearn_version) VALUES (?,?,?,?,?,?,?,?,?)",
            (user_id, bundle["training_source"], bundle["n_samples"], m["accuracy"], m["precision_macro"],
             m["recall_macro"], m["f1_macro"], json.dumps(m), bundle["sklearn_version"]))


@bp.post("/model/retrain")
def model_retrain():
    if not g.get("is_admin"):
        raise ApiError("Only the administrator (the first registered account) can retrain the shared model.", 403)
    data = json_body()
    source = data.get("source", "default")
    if source == "default":
        path = current_app.config["TRAINING_DATA_PATH"]
        try:
            df, _ = parse_and_validate(open(path, "rb").read(), 50000)
        except (OSError, ValidationError):
            df = generate_dataset(6000, "mixed_interference", 42)
        label = "Simulated training dataset (6000 rows)"
    elif source == "dataset":
        dataset_id = num(data, "dataset_id", 1, 2**31 - 1, "Dataset", integer=True)
        ds = get_dataset(dataset_id, g.user["id"])
        if ds is None:
            raise ApiError("Dataset not found.", 404, field="dataset_id")
        if not ds["has_labels"]:
            raise ApiError("That dataset has no interference_level labels, so it cannot be used for training.", 422)
        from .services import load_records
        df = load_records(dataset_id)
        label = f"Dataset: {ds['name']}" + (" (simulated)" if ds["is_simulated"] else "")
    else:
        raise ApiError("Choose a valid training source.", field="source")
    try:
        bundle = ml.train_model(df, label)
    except ml.ModelError as exc:
        raise ApiError(str(exc), 422)
    ml.save_bundle(bundle, current_app.config["MODEL_PATH"])
    record_model_run(bundle, g.user["id"])
    payload = _model_payload(bundle)
    payload["message"] = f"Model retrained. Hold-out accuracy {bundle['metrics']['accuracy'] * 100:.1f}%."
    return jsonify(payload)


# ---------------------------------------------------------------- alerts and rules

@bp.get("/alerts")
def list_alerts():
    status, severity = request.args.get("status"), request.args.get("severity")
    sql, params = "SELECT * FROM alerts WHERE user_id = ?", [g.user["id"]]
    if status in ("open", "acknowledged", "resolved"):
        sql += " AND status = ?"
        params.append(status)
    if severity in ("info", "warning", "critical"):
        sql += " AND severity = ?"
        params.append(severity)
    rows = query_all(sql + " ORDER BY id DESC LIMIT 500", params)
    counts = {r["status"]: r["n"] for r in query_all(
        "SELECT status, COUNT(*) AS n FROM alerts WHERE user_id = ? GROUP BY status", (g.user["id"],))}
    return jsonify({"alerts": [dict(r) for r in rows],
                    "counts": {s: counts.get(s, 0) for s in ("open", "acknowledged", "resolved")}})


@bp.post("/alerts/<int:alert_id>/status")
def alert_status(alert_id):
    status = json_body().get("status")
    if status not in ("open", "acknowledged", "resolved"):
        raise ApiError("Status must be open, acknowledged or resolved.", field="status")
    if query_one("SELECT id FROM alerts WHERE id = ? AND user_id = ?", (alert_id, g.user["id"])) is None:
        raise ApiError("Alert not found.", 404)
    execute("UPDATE alerts SET status = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
            (status, alert_id, g.user["id"]))
    return jsonify({"message": f"Alert marked {status}."})


@bp.delete("/alerts/<int:alert_id>")
def alert_delete(alert_id):
    if query_one("SELECT id FROM alerts WHERE id = ? AND user_id = ?", (alert_id, g.user["id"])) is None:
        raise ApiError("Alert not found.", 404)
    execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (alert_id, g.user["id"]))
    return jsonify({"message": "Alert deleted."})


@bp.post("/alerts/bulk")
def alerts_bulk():
    action = json_body().get("action")
    uid = g.user["id"]
    if action == "acknowledge_open":
        execute("UPDATE alerts SET status='acknowledged', updated_at=datetime('now') WHERE user_id=? AND status='open'", (uid,))
    elif action == "resolve_all":
        execute("UPDATE alerts SET status='resolved', updated_at=datetime('now') WHERE user_id=? AND status!='resolved'", (uid,))
    elif action == "delete_resolved":
        execute("DELETE FROM alerts WHERE user_id=? AND status='resolved'", (uid,))
    else:
        raise ApiError("Unknown bulk action.", field="action")
    return jsonify({"message": "Alerts updated."})


@bp.get("/alert-rules")
def list_rules():
    rows = query_all("SELECT * FROM alert_rules WHERE user_id = ? ORDER BY id", (g.user["id"],))
    return jsonify({"rules": [dict(r, enabled=bool(r["enabled"])) for r in rows], "metrics": RULE_METRICS})


@bp.post("/alert-rules")
def create_rule():
    data = json_body()
    metric, op, severity = data.get("metric"), data.get("operator"), data.get("severity")
    if metric not in RULE_METRICS:
        raise ApiError("Choose a valid metric.", field="metric")
    if op not in ("<", "<=", ">", ">="):
        raise ApiError("Choose a valid comparison.", field="operator")
    if severity not in ("info", "warning", "critical"):
        raise ApiError("Choose a valid severity.", field="severity")
    threshold = num(data, "threshold", -1000, 1000, "Threshold")
    name = clean_name(data.get("name"), f"{RULE_METRICS[metric]} {op} {threshold:g}", 60)
    rule_id = execute("INSERT INTO alert_rules (user_id, name, metric, operator, threshold, severity) "
                      "VALUES (?,?,?,?,?,?)", (g.user["id"], name, metric, op, threshold, severity))
    return jsonify({"id": rule_id, "message": "Rule added."}), 201


@bp.post("/alert-rules/<int:rule_id>/toggle")
def toggle_rule(rule_id):
    row = query_one("SELECT enabled FROM alert_rules WHERE id = ? AND user_id = ?", (rule_id, g.user["id"]))
    if row is None:
        raise ApiError("Rule not found.", 404)
    execute("UPDATE alert_rules SET enabled = ? WHERE id = ?", (0 if row["enabled"] else 1, rule_id))
    return jsonify({"enabled": not row["enabled"]})


@bp.delete("/alert-rules/<int:rule_id>")
def delete_rule(rule_id):
    if query_one("SELECT id FROM alert_rules WHERE id = ? AND user_id = ?", (rule_id, g.user["id"])) is None:
        raise ApiError("Rule not found.", 404)
    execute("DELETE FROM alert_rules WHERE id = ?", (rule_id,))
    return jsonify({"message": "Rule deleted."})


# ---------------------------------------------------------------- signal lab (simulated IQ)

@bp.post("/signal-lab/run")
def signal_lab():
    data = json_body()
    fs = num(data, "sample_rate_mhz", 5, 100, "Sample rate")
    duration = num(data, "duration_us", 50, 2000, "Capture duration")
    noise = num(data, "noise_power_dbm", -120, -60, "Noise power")
    seed = num(data, "seed", 0, 2**31 - 1, "Seed", required=False, integer=True)
    carriers = data.get("carriers")
    if not isinstance(carriers, list) or not 1 <= len(carriers) <= 4:
        raise ApiError("Add between 1 and 4 carriers.", field="carriers")
    offsets, snrs = [], []
    for i, c in enumerate(carriers, 1):
        if not isinstance(c, dict):
            raise ApiError(f"Carrier {i} is invalid.", field="carriers")
        offsets.append(num(c, "offset_mhz", -fs * 0.45, fs * 0.45, f"Carrier {i} offset"))
        snrs.append(num(c, "snr_db", 3, 60, f"Carrier {i} SNR"))
    result = sp.analyse_iq(dict(sample_rate_mhz=fs, duration_us=duration, carrier_offsets_mhz=offsets,
                                carrier_snr_db=snrs, noise_power_dbm=noise, seed=seed))
    result["requested"] = [{"offset_mhz": o, "snr_db": s} for o, s in zip(offsets, snrs)]
    return jsonify(result)


# ---------------------------------------------------------------- dashboard and profile

@bp.get("/dashboard")
def dashboard_data():
    uid = g.user["id"]
    one = lambda sql: query_one(sql, (uid,))["n"]  # noqa: E731
    bundle = get_bundle()
    recent = query_all("SELECT id, name, high_risk_pct, avg_snr_db, n_records, created_at, is_simulated "
                       "FROM analyses WHERE user_id = ? ORDER BY id DESC LIMIT 10", (uid,))
    latest = query_one("SELECT result_json FROM analyses WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,))
    risk_counts = json.loads(latest["result_json"])["risk_counts"] if latest else None
    alerts = query_all("SELECT id, severity, title, message, status, created_at FROM alerts "
                       "WHERE user_id = ? AND status = 'open' ORDER BY id DESC LIMIT 5", (uid,))
    return jsonify({
        "kpis": {
            "datasets": one("SELECT COUNT(*) AS n FROM datasets WHERE user_id = ?"),
            "analyses": one("SELECT COUNT(*) AS n FROM analyses WHERE user_id = ?"),
            "predictions": one("SELECT COUNT(*) AS n FROM predictions WHERE user_id = ?"),
            "open_alerts": one("SELECT COUNT(*) AS n FROM alerts WHERE user_id = ? AND status = 'open'"),
            "model_accuracy": bundle["metrics"]["accuracy"],
            "latest_high_risk_pct": recent[0]["high_risk_pct"] if recent else None,
        },
        "recent_analyses": [dict(r, is_simulated=bool(r["is_simulated"])) for r in reversed(recent)],
        "latest_risk_counts": risk_counts,
        "open_alerts": [dict(a) for a in alerts],
        "global_importance": bundle["importances"]["impurity"],
        "feature_labels": ml.FEATURE_LABELS,
    })


@bp.post("/profile/password")
def change_password():
    data = json_body()
    user = query_one("SELECT * FROM users WHERE id = ?", (g.user["id"],))
    if not check_password_hash(user["password_hash"], str(data.get("current_password", ""))):
        raise ApiError("Current password is incorrect.", field="current_password")
    new = str(data.get("new_password", ""))
    problem = validate_password(new)
    if problem:
        raise ApiError(problem, field="new_password")
    if new != data.get("confirm_password"):
        raise ApiError("New passwords do not match.", field="confirm_password")
    execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.user["id"]))
    return jsonify({"message": "Password updated."})


@bp.post("/profile/delete")
def delete_account():
    from flask import session
    data = json_body()
    user = query_one("SELECT * FROM users WHERE id = ?", (g.user["id"],))
    if not check_password_hash(user["password_hash"], str(data.get("password", ""))):
        raise ApiError("Password is incorrect.", field="password")
    execute("DELETE FROM users WHERE id = ?", (g.user["id"],))
    session.clear()
    return jsonify({"message": "Account deleted.", "redirect": "/login"})
