"""CSV upload validation and cleaning.

Rules:
* required columns: frequency_mhz, rssi_dbm, noise_dbm, bandwidth_mhz
* optional columns: timestamp, channel_utilization_pct, overlapping_signals,
  retry_rate_pct, interference_level (Low/Medium/High), data_source
* rows with invalid required values are dropped and reported
* invalid optional values become empty (NaN) and are reported
"""
from __future__ import annotations

import io

import numpy as np
import pandas as pd

REQUIRED = ["frequency_mhz", "rssi_dbm", "noise_dbm", "bandwidth_mhz"]
OPTIONAL_NUMERIC = ["channel_utilization_pct", "overlapping_signals", "retry_rate_pct"]
RECORD_COLUMNS = ["timestamp"] + REQUIRED + OPTIONAL_NUMERIC + ["interference_level"]

# Accepted value ranges (inclusive).
RANGES = {
    "frequency_mhz": (300, 7200),
    "rssi_dbm": (-120, 0),
    "noise_dbm": (-130, -40),
    "bandwidth_mhz": (1, 320),
    "channel_utilization_pct": (0, 100),
    "overlapping_signals": (0, 100),
    "retry_rate_pct": (0, 100),
}

ALIASES = {
    "freq": "frequency_mhz", "freq_mhz": "frequency_mhz", "frequency": "frequency_mhz",
    "rssi": "rssi_dbm", "signal_dbm": "rssi_dbm",
    "noise": "noise_dbm", "noise_floor_dbm": "noise_dbm", "noise_floor": "noise_dbm",
    "bandwidth": "bandwidth_mhz", "bw_mhz": "bandwidth_mhz", "bw": "bandwidth_mhz",
    "utilization": "channel_utilization_pct", "channel_utilization": "channel_utilization_pct",
    "util_pct": "channel_utilization_pct",
    "overlaps": "overlapping_signals", "overlapping_networks": "overlapping_signals",
    "retry_rate": "retry_rate_pct", "retries_pct": "retry_rate_pct",
    "label": "interference_level", "risk": "interference_level",
    "interference": "interference_level", "time": "timestamp", "datetime": "timestamp",
}


class ValidationError(ValueError):
    """Raised when a file cannot be used at all. Carries a list of readable messages."""

    def __init__(self, messages, report=None):
        super().__init__("; ".join(messages))
        self.messages = list(messages)
        self.report = report or {}


def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    cols = []
    for c in df.columns:
        key = str(c).strip().lower().replace(" ", "_").replace("-", "_")
        key = key.lstrip("\ufeff")
        cols.append(ALIASES.get(key, key))
    df = df.copy()
    df.columns = cols
    return df


def read_csv_bytes(raw: bytes, max_rows: int) -> pd.DataFrame:
    """Decode and parse uploaded bytes, raising ValidationError with clear messages."""
    if not raw or not raw.strip():
        raise ValidationError(["The file is empty."])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError(["The file is not valid UTF-8 text. Save it as 'CSV UTF-8' and try again."])
    try:
        df = pd.read_csv(io.StringIO(text), skipinitialspace=True)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise ValidationError([f"The file could not be parsed as CSV: {exc}"])
    if len(df) > max_rows:
        raise ValidationError([f"The file has {len(df):,} rows. The limit is {max_rows:,} rows per dataset."])
    return df


def validate_dataframe(df: pd.DataFrame, max_rows: int = 20000):
    """Validate and clean a parsed CSV.

    Returns (clean_df, report). Raises ValidationError when nothing usable remains.
    """
    df = _normalise_columns(df)
    if len(df) == 0:
        raise ValidationError(["The file has a header but no data rows."])
    if len(df) > max_rows:
        raise ValidationError([f"The file has {len(df):,} rows. The limit is {max_rows:,} rows per dataset."])

    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValidationError([
            f"Missing required column(s): {', '.join(missing)}.",
            f"Required columns are: {', '.join(REQUIRED)}.",
        ])

    errors, warnings = [], []
    rows_in = len(df)
    line_no = pd.Series(np.arange(len(df)) + 2, index=df.index)  # CSV line numbers (header = line 1)

    clean = pd.DataFrame(index=df.index)
    clean["timestamp"] = None
    if "timestamp" in df.columns:
        ts = pd.to_datetime(df["timestamp"], errors="coerce")
        bad_ts = int(ts.isna().sum())
        if bad_ts:
            warnings.append(f"{bad_ts} timestamp value(s) could not be read and were left empty.")
        clean["timestamp"] = ts.dt.strftime("%Y-%m-%d %H:%M:%S")
        clean.loc[ts.isna(), "timestamp"] = None

    # Required numeric columns: invalid values drop the whole row.
    valid = pd.Series(True, index=df.index)
    for col in REQUIRED:
        num = pd.to_numeric(df[col], errors="coerce")
        lo, hi = RANGES[col]
        bad = num.isna() | (num < lo) | (num > hi)
        if bad.any():
            first = line_no[bad].head(5).tolist()
            errors.append(
                f"{int(bad.sum())} row(s) have a missing or out-of-range '{col}' "
                f"(allowed {lo} to {hi}); first at line(s) {', '.join(map(str, first))}.")
        valid &= ~bad
        clean[col] = num

    # Optional numeric columns: invalid values are blanked, rows are kept.
    absent_optional = []
    for col in OPTIONAL_NUMERIC:
        if col not in df.columns:
            absent_optional.append(col)
            clean[col] = np.nan
            continue
        num = pd.to_numeric(df[col], errors="coerce")
        lo, hi = RANGES[col]
        bad = num.isna() | (num < lo) | (num > hi)
        n_bad = int((bad & df[col].notna()).sum())
        if n_bad:
            warnings.append(f"{n_bad} invalid value(s) in '{col}' were left empty.")
        num[bad] = np.nan
        clean[col] = num
    if absent_optional:
        warnings.append(
            "Optional column(s) not provided: " + ", ".join(absent_optional)
            + ". The model uses its training median for these when predicting.")

    # Optional label column.
    clean["interference_level"] = None
    has_labels = False
    if "interference_level" in df.columns:
        lab = df["interference_level"].astype(str).str.strip().str.capitalize()
        ok = lab.isin(["Low", "Medium", "High"])
        n_bad = int((~ok & df["interference_level"].notna()).sum())
        if n_bad:
            warnings.append(f"{n_bad} value(s) in 'interference_level' are not Low/Medium/High and were ignored.")
        clean["interference_level"] = lab.where(ok, None)
        has_labels = bool(ok.any())

    is_simulated_flag = False
    if "data_source" in df.columns:
        is_simulated_flag = bool(df["data_source"].astype(str).str.lower().str.contains("simulat").all())

    extra = [c for c in df.columns if c not in RECORD_COLUMNS and c != "data_source"]
    if extra:
        warnings.append("Ignored unknown column(s): " + ", ".join(map(str, extra)) + ".")

    clean = clean[valid].reset_index(drop=True)
    rows_valid = len(clean)
    if rows_valid == 0:
        raise ValidationError(["No valid rows were found."] + errors)

    report = {
        "rows_in": rows_in,
        "rows_valid": rows_valid,
        "rows_dropped": rows_in - rows_valid,
        "errors": errors,       # row-level problems (rows were dropped)
        "warnings": warnings,   # column-level notes (rows were kept)
        "has_labels": has_labels,
        "declared_simulated": is_simulated_flag,
        "missing_optional": absent_optional,
    }
    return clean[RECORD_COLUMNS], report


def parse_and_validate(raw: bytes, max_rows: int = 20000):
    """Convenience wrapper: bytes -> (clean_df, report)."""
    return validate_dataframe(read_csv_bytes(raw, max_rows), max_rows)


def csv_safe(value):
    """Neutralise spreadsheet formula injection in text cells written to CSV."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
