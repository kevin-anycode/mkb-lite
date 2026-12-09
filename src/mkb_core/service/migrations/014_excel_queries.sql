-- Excel 自然语言查数历史：一次提问一条记录，完整四态结果存 result_json，
-- 便于回看与统计；查询本身只读 Excel，本表是服务唯一写入点。
CREATE TABLE IF NOT EXISTS excel_queries (
    id TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    question TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('filter', 'aggregate', 'unknown', 'unavailable')),
    sheet TEXT,
    understood INTEGER NOT NULL DEFAULT 0,
    columns_json TEXT NOT NULL DEFAULT '[]',
    result_json TEXT NOT NULL,
    engine TEXT,
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_excel_queries_created ON excel_queries(created_at DESC);
