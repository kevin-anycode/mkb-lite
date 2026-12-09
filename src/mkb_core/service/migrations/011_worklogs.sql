CREATE TABLE IF NOT EXISTS worklog_entries (
    id TEXT PRIMARY KEY,
    entry_date TEXT NOT NULL,
    title TEXT NOT NULL,
    hours REAL NOT NULL DEFAULT 0,
    start_time TEXT,
    end_time TEXT,
    status TEXT NOT NULL DEFAULT 'done' CHECK(status IN ('planned', 'done')),
    attachments_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_worklog_entries_date ON worklog_entries(entry_date);
