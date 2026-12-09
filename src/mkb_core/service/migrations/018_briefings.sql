-- 每日简报：研究主题与报告
CREATE TABLE research_topics (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    feed_urls_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'idle',
    created_at TEXT NOT NULL
);

CREATE TABLE briefing_reports (
    id TEXT PRIMARY KEY,
    topic_id TEXT NOT NULL,
    report_date TEXT NOT NULL,
    title TEXT NOT NULL,
    overview TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready',
    created_at TEXT NOT NULL,
    UNIQUE(topic_id, report_date)
);

CREATE INDEX idx_briefing_reports_topic ON briefing_reports(topic_id, report_date DESC);
