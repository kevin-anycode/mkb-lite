-- 重复文档扫描：runs 记一次扫描（状态机 SCANNING/PAUSED/COMPLETED/CANCELLED/FAILED），
-- groups/members 存发现结果；新扫描启动时清空上一轮 groups/members（runs 保留历史行）。
-- 扫描是只读发现：本迁移的三张表是本功能唯一的写入点，绝不触及用户文件。
CREATE TABLE IF NOT EXISTS duplicate_scan_runs (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK(state IN ('SCANNING', 'PAUSED', 'COMPLETED', 'CANCELLED', 'FAILED')),
    phase TEXT NOT NULL DEFAULT 'name' CHECK(phase IN ('name', 'exact', 'text', 'done')),
    roots_json TEXT NOT NULL DEFAULT '[]',
    total_files INTEGER NOT NULL DEFAULT 0 CHECK(total_files >= 0),
    processed_files INTEGER NOT NULL DEFAULT 0 CHECK(processed_files >= 0),
    skipped_files INTEGER NOT NULL DEFAULT 0 CHECK(skipped_files >= 0),
    error TEXT,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS duplicate_scan_groups (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES duplicate_scan_runs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('NAME', 'EXACT', 'TEXT_SAME', 'SIMILAR')),
    member_count INTEGER NOT NULL CHECK(member_count >= 2),
    total_bytes INTEGER NOT NULL CHECK(total_bytes >= 0),
    similarity REAL CHECK(similarity IS NULL OR (similarity >= 0 AND similarity <= 1)),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_duplicate_scan_groups_run ON duplicate_scan_groups(run_id);

CREATE TABLE IF NOT EXISTS duplicate_scan_members (
    group_id TEXT NOT NULL REFERENCES duplicate_scan_groups(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL,
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    parent_path TEXT NOT NULL,
    extension TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
    modified_ns INTEGER NOT NULL CHECK(modified_ns >= 0),
    position INTEGER NOT NULL,
    PRIMARY KEY (group_id, path)
);

CREATE INDEX IF NOT EXISTS idx_duplicate_scan_members_run ON duplicate_scan_members(run_id);
