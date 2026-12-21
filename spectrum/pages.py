"""HTML page routes. Pages render the shell; data is loaded through the JSON API."""
from __future__ import annotations

import io

import pandas as pd
from flask import Blueprint, Response, abort, g, redirect, render_template, url_for

from .auth import login_required
from .db import query_all, query_one
from .services import dataset_dict, get_dataset, load_records
from .validation import csv_safe

bp = Blueprint("pages", __name__)


@bp.route("/")
def index():
    return redirect(url_for("pages.dashboard" if g.user else "auth.login"))


@bp.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", page="dashboard")


@bp.route("/datasets")
@login_required
def datasets():
    return render_template("datasets.html", page="datasets")


@bp.route("/datasets/<int:dataset_id>")
@login_required
def dataset_detail(dataset_id):
    row = get_dataset(dataset_id, g.user["id"])
    if row is None:
        abort(404)
    preview = query_all(
        "SELECT id, timestamp, frequency_mhz, rssi_dbm, noise_dbm, bandwidth_mhz, channel_utilization_pct, "
        "overlapping_signals, retry_rate_pct, interference_level FROM signal_records "
        "WHERE dataset_id = ? ORDER BY id LIMIT 100", (dataset_id,))
    stats = query_one(
        "SELECT COUNT(*) AS n, AVG(rssi_dbm) AS rssi, AVG(noise_dbm) AS noise, AVG(rssi_dbm - noise_dbm) AS snr, "
        "AVG(bandwidth_mhz) AS bw, MIN(frequency_mhz) AS fmin, MAX(frequency_mhz) AS fmax "
        "FROM signal_records WHERE dataset_id = ?", (dataset_id,))
    labels = query_all("SELECT interference_level AS label, COUNT(*) AS n FROM signal_records "
                       "WHERE dataset_id = ? AND interference_level IS NOT NULL GROUP BY interference_level", (dataset_id,))
    return render_template("dataset_detail.html", page="datasets", ds=dataset_dict(row),
                           preview=preview, stats=stats, labels={r["label"]: r["n"] for r in labels})


@bp.route("/datasets/<int:dataset_id>/download")
@login_required
def dataset_download(dataset_id):
    row = get_dataset(dataset_id, g.user["id"])
    if row is None:
        abort(404)
    df = load_records(dataset_id).drop(columns=["record_id"])
    df["data_source"] = "simulated" if row["is_simulated"] else "user_supplied"
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in csv_safe(row["name"]))[:60] or "dataset"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'})


@bp.route("/analysis")
@login_required
def analysis():
    return render_template("analysis.html", page="analysis", analysis_id=None)


@bp.route("/analysis/<int:analysis_id>")
@login_required
def analysis_view(analysis_id):
    row = query_one("SELECT id FROM analyses WHERE id = ? AND user_id = ?", (analysis_id, g.user["id"]))
    if row is None:
        abort(404)
    return render_template("analysis.html", page="history", analysis_id=analysis_id)


@bp.route("/predict")
@login_required
def predict():
    return render_template("predict.html", page="predict")


@bp.route("/model")
@login_required
def model():
    return render_template("model.html", page="model")


@bp.route("/alerts")
@login_required
def alerts():
    return render_template("alerts.html", page="alerts")


@bp.route("/history")
@login_required
def history():
    return render_template("history.html", page="history")


@bp.route("/signal-lab")
@login_required
def signal_lab():
    return render_template("lab.html", page="lab")


@bp.route("/profile")
@login_required
def profile():
    return render_template("profile.html", page="profile")
