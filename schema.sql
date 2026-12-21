-- SQLite schema for the Smart Spectrum Analyzer.
-- All statements are idempotent (IF NOT EXISTS) so init_db() can run on every start.

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_login_at TEXT
);

-- A dataset is a collection of signal measurement records (simulated or uploaded).
CREATE TABLE IF NOT EXISTS datasets (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name              TEXT NOT NULL,
    description       TEXT,
    source            TEXT NOT NULL CHECK (source IN ('generated', 'sample', 'uploaded')),
    is_simulated      INTEGER NOT NULL DEFAULT 0,
    scenario          TEXT,
    original_filename TEXT,
    row_count         INTEGER NOT NULL DEFAULT 0,
    has_labels        INTEGER NOT NULL DEFAULT 0,
    warnings          TEXT,                      -- JSON list of validation warnings
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_datasets_user ON datasets(user_id);

CREATE TABLE IF NOT EXISTS signal_records (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id              INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    timestamp               TEXT,
    frequency_mhz           REAL NOT NULL,
    rssi_dbm                REAL NOT NULL,
    noise_dbm               REAL NOT NULL,
    bandwidth_mhz           REAL NOT NULL,
    channel_utilization_pct REAL,
    overlapping_signals     REAL,
    retry_rate_pct          REAL,
    interference_level      TEXT CHECK (interference_level IN ('Low', 'Medium', 'High') OR interference_level IS NULL)
);
CREATE INDEX IF NOT EXISTS idx_records_dataset ON signal_records(dataset_id);

-- One saved analysis run (shown in "Analysis history").
CREATE TABLE IF NOT EXISTS analyses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dataset_id    INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    name          TEXT NOT NULL,
    dataset_name  TEXT NOT NULL,
    is_simulated  INTEGER NOT NULL DEFAULT 0,
    n_records     INTEGER NOT NULL,
    high_risk_pct REAL NOT NULL,
    avg_snr_db    REAL,
    summary_json  TEXT NOT NULL,
    result_json   TEXT NOT NULL,
    model_trained_at TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_analyses_user ON analyses(user_id);

-- Per-record predictions of an analysis (used for CSV report export).
CREATE TABLE IF NOT EXISTS analysis_results (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id             INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    record_id               INTEGER,
    timestamp               TEXT,
    frequency_mhz           REAL,
    rssi_dbm                REAL,
    noise_dbm               REAL,
    snr_db                  REAL,
    bandwidth_mhz           REAL,
    channel_utilization_pct REAL,
    overlapping_signals     REAL,
    retry_rate_pct          REAL,
    predicted_risk          TEXT,
    confidence              REAL,
    p_low                   REAL,
    p_medium                REAL,
    p_high                  REAL
);
CREATE INDEX IF NOT EXISTS idx_results_analysis ON analysis_results(analysis_id);

-- Single manual predictions from the "Risk prediction" page.
CREATE TABLE IF NOT EXISTS predictions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    inputs_json    TEXT NOT NULL,
    predicted_risk TEXT NOT NULL,
    confidence     REAL NOT NULL,
    probabilities_json TEXT NOT NULL,
    explanation_json   TEXT NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_predictions_user ON predictions(user_id);

-- Threshold rules evaluated after every analysis.
CREATE TABLE IF NOT EXISTS alert_rules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    metric     TEXT NOT NULL,
    operator   TEXT NOT NULL CHECK (operator IN ('<', '<=', '>', '>=')),
    threshold  REAL NOT NULL,
    severity   TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    enabled    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rules_user ON alert_rules(user_id);

CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    severity    TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    category    TEXT NOT NULL CHECK (category IN ('rule', 'prediction', 'analysis')),
    title       TEXT NOT NULL,
    message     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved')),
    source_type TEXT,
    source_id   INTEGER,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_alerts_user ON alerts(user_id, status);

-- History of model (re)training runs.
CREATE TABLE IF NOT EXISTS model_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    trained_by       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    training_source  TEXT NOT NULL,
    n_samples        INTEGER NOT NULL,
    accuracy         REAL NOT NULL,
    precision_macro  REAL NOT NULL,
    recall_macro     REAL NOT NULL,
    f1_macro         REAL NOT NULL,
    metrics_json     TEXT NOT NULL,
    sklearn_version  TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
