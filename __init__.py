"""Smart Spectrum Analyzer & Wireless Interference Prediction Platform (Flask application factory)."""
from __future__ import annotations

import secrets

from flask import Flask, g, jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException

from .config import Config
from .db import close_db, init_db, query_one


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    init_db(app)
    app.teardown_appcontext(close_db)

    from . import api, auth, ml, pages

    app.register_blueprint(auth.bp)
    app.register_blueprint(pages.bp)
    app.register_blueprint(api.bp)

    # Make sure a model exists (retrained from the bundled simulated data if the file is unusable)
    # and that the training history table has a baseline row.
    with app.app_context():
        bundle = ml.ensure_model(app.config["MODEL_PATH"], app.config["TRAINING_DATA_PATH"])
        if query_one("SELECT COUNT(*) AS n FROM model_runs")["n"] == 0:
            api.record_model_run(bundle, None)

    @app.before_request
    def _before():
        auth.load_user()
        session.setdefault("csrf_token", secrets.token_hex(16))
        # CSRF protection for all state-changing requests.
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if not sent or not secrets.compare_digest(sent, session["csrf_token"]):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Your session expired. Reload the page and try again."}), 400
                return render_template("error.html", code=400, title="Session expired",
                                       message="Reload the page and try again."), 400

    @app.context_processor
    def _inject():
        open_alerts = 0
        if g.get("user"):
            open_alerts = query_one("SELECT COUNT(*) AS n FROM alerts WHERE user_id = ? AND status = 'open'",
                                    (g.user["id"],))["n"]
        return {"csrf_token": session.get("csrf_token", ""), "current_user": g.get("user"),
                "open_alert_count": open_alerts, "is_admin": g.get("is_admin", False)}

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "frame-ancestors 'none'; form-action 'self'")
        if request.path.startswith("/api/") or request.path in ("/login", "/register"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(HTTPException)
    def _http_error(err: HTTPException):
        titles = {404: "Page not found", 403: "Not allowed", 405: "Method not allowed",
                  413: "File too large", 429: "Too many requests"}
        messages = {404: "That page or record does not exist, or it belongs to another account.",
                    413: "The upload is larger than the 5 MB limit.",
                    405: "That action is not available for this address."}
        if request.path.startswith("/api/"):
            return jsonify({"error": messages.get(err.code, err.description)}), err.code
        return render_template("error.html", code=err.code, title=titles.get(err.code, err.name),
                               message=messages.get(err.code, err.description)), err.code

    @app.errorhandler(Exception)
    def _server_error(err):
        app.logger.exception("Unhandled error")
        if request.path.startswith("/api/"):
            return jsonify({"error": "Something went wrong on the server. Please try again."}), 500
        return render_template("error.html", code=500, title="Something went wrong",
                               message="The server hit an unexpected error. Please try again."), 500

    @app.cli.command("init-db")
    def _init_db_cmd():
        init_db(app)
        print("Database initialised.")

    return app
