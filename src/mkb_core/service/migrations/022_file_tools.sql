-- 文件工具箱：只记录输出结果；原文件永远只读，不覆盖、不移动。
CREATE TABLE IF NOT EXISTS tool_jobs (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    input_paths_json TEXT NOT NULL DEFAULT '[]',
    output_path TEXT,
    output_name TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0 CHECK(size_bytes >= 0),
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tool_jobs_created ON tool_jobs(created_at DESC);
