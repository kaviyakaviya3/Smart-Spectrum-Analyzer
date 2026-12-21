"""User registration, login, logout and the login_required decorator."""
from __future__ import annotations

import re
import secrets
import time
from functools import wraps
from urllib.parse import urlparse

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import execute, query_one
from .services import create_default_rules

bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_failed: dict[str, list[float]] = {}  # simple in-memory login throttle (per process)
MAX_FAILS, WINDOW = 5, 300


def _throttled(key: str) -> bool:
    now = time.time()
    _failed[key] = [t for t in _failed.get(key, []) if now - t < WINDOW]
    return len(_failed[key]) >= MAX_FAILS


def _safe_next(target: str | None) -> str:
    """Only allow redirects to local paths."""
    if target:
        parsed = urlparse(target)
        if not parsed.scheme and not parsed.netloc and target.startswith("/") and not target.startswith("//"):
            return target
    return url_for("pages.dashboard")


def validate_password(password: str) -> str | None:
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number."
    return None


def load_user():
    """Attach the logged-in user (if any) to flask.g before every request."""
    g.user = None
    uid = session.get("user_id")
    if uid:
        row = query_one("SELECT id, username, email, created_at FROM users WHERE id = ?", (uid,))
        if row is None:
            session.clear()
        else:
            g.user = row
            first = query_one("SELECT MIN(id) AS m FROM users")
            g.is_admin = first["m"] == row["id"]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Please sign in to continue."}), 401
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("pages.dashboard"))
    form = {"username": "", "email": ""}
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        form = {"username": username, "email": email}
        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-30 characters: letters, numbers, dot, dash or underscore."
        elif not EMAIL_RE.match(email) or len(email) > 120:
            error = "Enter a valid email address."
        elif validate_password(password):
            error = validate_password(password)
        elif password != confirm:
            error = "Passwords do not match."
        elif query_one("SELECT id FROM users WHERE username = ? OR email = ?", (username, email)):
            error = "That username or email is already registered."
        if error:
            flash(error, "error")
        else:
            uid = execute("INSERT INTO users (username, email, password_hash) VALUES (?,?,?)",
                          (username, email, generate_password_hash(password)))
            create_default_rules(uid)
            session.clear()
            session["csrf_token"] = secrets.token_hex(16)  # rotate token on login
            session["user_id"] = uid
            session.permanent = True
            flash("Account created. Load a sample dataset to get started.", "success")
            return redirect(url_for("pages.dashboard"))
    return render_template("register.html", form=form), (400 if request.method == "POST" else 200)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("pages.dashboard"))
    ident = ""
    if request.method == "POST":
        ident = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        key = ident.lower() + "|" + (request.remote_addr or "")
        if _throttled(key):
            flash("Too many failed attempts. Wait a few minutes and try again.", "error")
            return render_template("login.html", identifier=ident), 429
        user = query_one("SELECT * FROM users WHERE username = ? OR email = ?", (ident, ident))
        if user and check_password_hash(user["password_hash"], password):
            _failed.pop(key, None)
            session.clear()
            session["csrf_token"] = secrets.token_hex(16)
            session["user_id"] = user["id"]
            session.permanent = True
            execute("UPDATE users SET last_login_at = datetime('now') WHERE id = ?", (user["id"],))
            return redirect(_safe_next(request.args.get("next")))
        _failed.setdefault(key, []).append(time.time())
        flash("Incorrect username/email or password.", "error")
        return render_template("login.html", identifier=ident), 401
    return render_template("login.html", identifier=ident)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))
