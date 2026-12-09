-- 离线授权与试用：单行授权状态 + 每日用量计数。
CREATE TABLE IF NOT EXISTS license_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    trial_started_at TEXT,
    license_text TEXT,
    activated_at TEXT,
    last_seen_at TEXT
);

INSERT OR IGNORE INTO license_state(id) VALUES (1);

-- 免费版每日配额：day 为用户本地日期（YYYY-MM-DD）。
CREATE TABLE IF NOT EXISTS usage_counters (
    day TEXT NOT NULL,
    feature TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
    PRIMARY KEY (day, feature)
);
