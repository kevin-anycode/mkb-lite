CREATE TABLE IF NOT EXISTS import_root_files (
    root_id TEXT NOT NULL REFERENCES import_roots(id) ON DELETE CASCADE,
    source_path TEXT NOT NULL,
    normalized_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
    modified_ns INTEGER NOT NULL CHECK(modified_ns >= 0),
    PRIMARY KEY(root_id, normalized_path)
);

CREATE INDEX IF NOT EXISTS idx_import_root_files_hash
ON import_root_files(root_id, content_hash);
