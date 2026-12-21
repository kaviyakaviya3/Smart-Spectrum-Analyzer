"""Application configuration.

All values can be overridden with environment variables so the same code runs
locally (Windows/Linux/macOS) and on Render.
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # project root
INSTANCE_DIR = BASE_DIR / "instance"
DATA_DIR = BASE_DIR / "data"
MODEL_DIR = BASE_DIR / "models"


def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, else create/read a local key file."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    key_file = INSTANCE_DIR / "secret_key.txt"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    return key


class Config:
    SECRET_KEY = _load_secret_key()
    DATABASE_PATH = os.environ.get("DATABASE_PATH", str(INSTANCE_DIR / "spectrum.db"))
    MODEL_PATH = os.environ.get("MODEL_PATH", str(MODEL_DIR / "spectrum_rf.joblib"))
    TRAINING_DATA_PATH = str(DATA_DIR / "training_dataset_simulated.csv")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB upload limit
    MAX_DATASET_ROWS = 20000
    MAX_GENERATED_ROWS = 10000
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 8 * 60 * 60  # 8 hours
    JSON_SORT_KEYS = False
    TESTING = False
