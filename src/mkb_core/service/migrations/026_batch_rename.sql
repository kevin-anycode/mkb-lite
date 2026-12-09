-- 批量重命名：记录每次成功执行的文件映射，支持一键撤销。
CREATE TABLE IF NOT EXISTS rename_operations (
    id TEXT PRIMARY KEY,
    items_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0 CHECK(undone IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_rename_operations_created
    ON rename_operations(created_at DESC);
