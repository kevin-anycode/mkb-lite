-- 扩展工作日志状态：新建/进行中/完成/取消（SQLite 无法修改 CHECK，重建表）
CREATE TABLE IF NOT EXISTS worklog_entries_new (
    id TEXT PRIMARY KEY,
    entry_date TEXT NOT NULL,
    title TEXT NOT NULL,
    hours REAL NOT NULL DEFAULT 0,
    start_time TEXT,
    end_time TEXT,
    status TEXT NOT NULL DEFAULT 'done' CHECK(status IN ('planned', 'in_progress', 'done', 'cancelled')),
    attachments_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO worklog_entries_new(
    id, entry_date, title, hours, start_time, end_time,
    status, attachments_json, created_at, updated_at
)
SELECT id, entry_date, title, hours, start_time, end_time,
       status, attachments_json, created_at, updated_at
FROM worklog_entries;
DROP TABLE worklog_entries;
ALTER TABLE worklog_entries_new RENAME TO worklog_entries;
CREATE INDEX IF NOT EXISTS idx_worklog_entries_date ON worklog_entries(entry_date);
