"""Shared fixtures: isolated app (temp database + temp model file) and a CSRF-aware client."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spectrum import create_app  # noqa: E402


class Client:
    """Thin wrapper around Flask's test client that adds the CSRF header automatically."""

    def __init__(self, flask_client):
        self.c = flask_client

    @property
    def token(self):
        with self.c.session_transaction() as s:
            return s.get("csrf_token", "")

    def get(self, *a, **k):
        return self.c.get(*a, **k)

    def _send(self, method, url, **k):
        headers = k.pop("headers", {})
        headers["X-CSRF-Token"] = self.token
        return getattr(self.c, method)(url, headers=headers, **k)

    def post(self, url, **k):
        return self._send("post", url, **k)

    def delete(self, url, **k):
        return self._send("delete", url, **k)

    def register(self, username="alice", email=None, password="Passw0rd1"):
        self.c.get("/register")
        return self.c.post("/register", data=dict(
            csrf_token=self.token, username=username, email=email or f"{username}@example.com",
            password=password, confirm_password=password))

    def login(self, ident, password="Passw0rd1"):
        self.c.get("/login")
        return self.c.post("/login", data=dict(csrf_token=self.token, identifier=ident, password=password))


@pytest.fixture()
def app(tmp_path):
    model_copy = tmp_path / "model.joblib"
    shutil.copy(ROOT / "models" / "spectrum_rf.joblib", model_copy)
    return create_app({"TESTING": True, "DATABASE_PATH": str(tmp_path / "test.db"), "MODEL_PATH": str(model_copy)})


@pytest.fixture()
def client(app):
    c = Client(app.test_client())
    c.register("alice")
    return c


@pytest.fixture()
def anon(app):
    return Client(app.test_client())


@pytest.fixture()
def sample_dataset(client):
    r = client.post("/api/datasets/load-sample", json={"sample": "balanced"})
    assert r.status_code == 201
    return r.json["id"]
