CREATE TABLE text_extracts (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('image', 'audio', 'video')),
    source_path TEXT NOT NULL,
    engine TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','done','failed','cancelled')),
    progress INTEGER NOT NULL DEFAULT 0,
    text_json TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_text_extracts_created ON text_extracts(created_at DESC);
