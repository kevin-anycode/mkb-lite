CREATE TABLE IF NOT EXISTS file_index_roots (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    source_path TEXT NOT NULL,
    normalized_path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_scan_at TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS file_index_files (
    normalized_path TEXT PRIMARY KEY,
    source_path TEXT NOT NULL,
    name TEXT NOT NULL,
    name_lc TEXT NOT NULL,
    parent_path TEXT NOT NULL,
    extension TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
    modified_ns INTEGER NOT NULL CHECK(modified_ns >= 0),
    pinyin_full TEXT NOT NULL,
    pinyin_initials TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS file_index_state (
    singleton_id INTEGER PRIMARY KEY CHECK(singleton_id = 1),
    last_scan_at TEXT,
    last_error TEXT
);

INSERT OR IGNORE INTO file_index_state(singleton_id) VALUES (1);
