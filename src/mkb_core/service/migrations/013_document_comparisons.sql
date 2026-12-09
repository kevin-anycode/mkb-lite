-- 多文档对比历史：一次对比一条记录，完整结果存 result_json，便于回看且不重算。
CREATE TABLE IF NOT EXISTS document_comparisons (
    id TEXT PRIMARY KEY,
    left_path TEXT NOT NULL,
    right_path TEXT NOT NULL,
    left_name TEXT NOT NULL,
    right_name TEXT NOT NULL,
    left_paragraphs INTEGER NOT NULL,
    right_paragraphs INTEGER NOT NULL,
    modified_count INTEGER NOT NULL DEFAULT 0,
    added_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    same_count INTEGER NOT NULL DEFAULT 0,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_document_comparisons_created ON document_comparisons(created_at DESC);
