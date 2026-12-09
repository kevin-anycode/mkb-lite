-- 文件索引：首次升级时自动加入所有本机磁盘；之后尊重用户的目录增删。
ALTER TABLE file_index_state ADD COLUMN auto_roots_version INTEGER NOT NULL DEFAULT 0;

-- 最近文件/排序用（名称前缀仍走 LIKE 扫描，单机索引量下足够快）。
CREATE INDEX IF NOT EXISTS idx_file_index_files_modified
    ON file_index_files(modified_ns DESC);
CREATE INDEX IF NOT EXISTS idx_file_index_files_name
    ON file_index_files(name_lc);
