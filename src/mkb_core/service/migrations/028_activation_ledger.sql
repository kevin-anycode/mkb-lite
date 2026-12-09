-- 激活台账（本机侧）：记录当前授权最近一次上报的席位使用情况。
-- 只有「已激活的付费授权」会上报，失败不影响本地激活；这里只缓存结果用于界面提示。
CREATE TABLE IF NOT EXISTS license_seat_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    license_id TEXT NOT NULL DEFAULT '',
    reported_at TEXT,
    machines INTEGER,
    seats INTEGER,
    checked_at TEXT,
    last_attempt_at TEXT
);

INSERT OR IGNORE INTO license_seat_state(id) VALUES (1);
