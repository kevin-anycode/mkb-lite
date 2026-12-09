CREATE TABLE IF NOT EXISTS model_installation (
    singleton_id INTEGER PRIMARY KEY CHECK(singleton_id = 1),
    status TEXT NOT NULL,
    profile TEXT,
    bytes_downloaded INTEGER NOT NULL DEFAULT 0 CHECK(bytes_downloaded >= 0),
    bytes_total INTEGER NOT NULL DEFAULT 0 CHECK(bytes_total >= 0),
    component_label TEXT,
    error_code TEXT,
    error_message TEXT,
    ai_available INTEGER NOT NULL DEFAULT 0 CHECK(ai_available IN (0, 1)),
    updated_at TEXT NOT NULL
);

INSERT OR IGNORE INTO model_installation(
    singleton_id, status, profile, bytes_downloaded, bytes_total,
    component_label, error_code, error_message, ai_available, updated_at
) VALUES (1, 'NOT_INSTALLED', NULL, 0, 0, NULL, NULL, NULL, 0, CURRENT_TIMESTAMP);
