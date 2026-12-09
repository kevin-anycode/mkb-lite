-- 网页一键收藏：bookmarklet / 应用内粘贴 URL 收藏的网页正文记录。
-- url_key 是归一化后的判重键（scheme+host 小写、去默认端口、剥追踪参数、去
-- fragment），UNIQUE 兜底并发重复收藏；文件名带唯一短 id 后缀，避免导入管线
-- 的同名覆盖。document_id 由异步导入任务产生，不在此记录，删除时按路径反查。
CREATE TABLE IF NOT EXISTS web_clips (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    url_key TEXT NOT NULL,
    title TEXT NOT NULL,
    knowledge_base_id TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    normalized_file_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_web_clips_url_key ON web_clips(url_key);
CREATE INDEX IF NOT EXISTS idx_web_clips_created ON web_clips(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_web_clips_normalized_path ON web_clips(normalized_file_path);
