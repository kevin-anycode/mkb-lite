CREATE TABLE IF NOT EXISTS mail_accounts (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('imap', 'eml')),
    display_name TEXT NOT NULL,
    address TEXT,
    server_host TEXT,
    server_port INTEGER,
    eml_directory TEXT,
    created_at TEXT NOT NULL,
    last_sync_at TEXT,
    last_sync_error TEXT
);

CREATE TABLE IF NOT EXISTS mail_folders (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES mail_accounts(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    last_seen_uid INTEGER NOT NULL DEFAULT 0 CHECK(last_seen_uid >= 0),
    last_sync_at TEXT,
    UNIQUE(account_id, name)
);

CREATE TABLE IF NOT EXISTS mail_messages (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES mail_accounts(id) ON DELETE CASCADE,
    folder_id TEXT NOT NULL,
    remote_id TEXT NOT NULL,
    thread_key TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    sender_address TEXT NOT NULL DEFAULT '',
    sender_display TEXT NOT NULL DEFAULT '',
    recipients_json TEXT NOT NULL DEFAULT '[]',
    sent_at TEXT,
    paragraphs_json TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT NOT NULL,
    analysis_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK(analysis_status IN ('PENDING', 'ANALYZED', 'NEEDS_MANUAL', 'SKIPPED')),
    analyzed_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(account_id, remote_id)
);

CREATE INDEX IF NOT EXISTS idx_mail_messages_thread ON mail_messages(thread_key);
CREATE INDEX IF NOT EXISTS idx_mail_messages_pending ON mail_messages(analysis_status, created_at);

CREATE TABLE IF NOT EXISTS mail_analyses (
    message_id TEXT PRIMARY KEY REFERENCES mail_messages(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    action_required INTEGER NOT NULL CHECK(action_required IN (0, 1)),
    action_title TEXT,
    action_owner TEXT NOT NULL DEFAULT 'unknown',
    due_at TEXT,
    due_text TEXT,
    priority TEXT NOT NULL DEFAULT 'normal',
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    evidence_json TEXT NOT NULL DEFAULT '[]',
    risks_json TEXT NOT NULL DEFAULT '[]',
    waiting_json TEXT NOT NULL DEFAULT '[]',
    model_available INTEGER NOT NULL DEFAULT 1 CHECK(model_available IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_todos (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES mail_accounts(id) ON DELETE CASCADE,
    thread_key TEXT NOT NULL,
    message_id TEXT NOT NULL REFERENCES mail_messages(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'unknown',
    due_at TEXT,
    priority TEXT NOT NULL DEFAULT 'normal',
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    evidence_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL
        CHECK(status IN ('SUGGESTED', 'CONFIRMED', 'DONE', 'IGNORED', 'RESOLVED')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    reminder_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_mail_todos_status ON mail_todos(status, due_at);
CREATE INDEX IF NOT EXISTS idx_mail_todos_thread ON mail_todos(thread_key);

CREATE TABLE IF NOT EXISTS mail_digests (
    id TEXT PRIMARY KEY,
    week_start TEXT NOT NULL,
    week_end TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(week_start)
);
