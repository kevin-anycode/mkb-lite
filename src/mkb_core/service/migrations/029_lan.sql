-- 局域网协作：设备、消息、传输、发件箱。
-- M1 只写入 lan_peers；消息/传输/发件箱在 M2/M3 启用，先按设计文档定稿建表，
-- 避免后续再改主键与索引。

CREATE TABLE IF NOT EXISTS lan_peers (
    device_id        TEXT PRIMARY KEY,
    display_name     TEXT NOT NULL DEFAULT '',
    hostname         TEXT NOT NULL DEFAULT '',
    ip               TEXT NOT NULL DEFAULT '',
    port             INTEGER NOT NULL DEFAULT 0,
    public_key       TEXT NOT NULL DEFAULT '',
    cert_fingerprint TEXT NOT NULL DEFAULT '',
    blocked          INTEGER NOT NULL DEFAULT 0 CHECK (blocked IN (0, 1)),
    visible          INTEGER NOT NULL DEFAULT 1 CHECK (visible IN (0, 1)),
    last_seen_at     TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lan_messages (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    group_id        TEXT NOT NULL,
    sender_id       TEXT NOT NULL,
    sender_name     TEXT NOT NULL,
    direction       TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    seq             INTEGER,
    kind            TEXT NOT NULL CHECK (kind IN ('text', 'file', 'system')),
    body            TEXT,
    attachment_id   TEXT,
    status          TEXT NOT NULL CHECK (status IN ('sending', 'sent', 'failed', 'received')),
    created_at      TEXT NOT NULL,
    read_at         TEXT
);

CREATE INDEX IF NOT EXISTS idx_lan_messages_conv_time
    ON lan_messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_lan_messages_sender
    ON lan_messages(sender_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_lan_messages_sender_seq
    ON lan_messages(sender_id, seq) WHERE seq IS NOT NULL;

CREATE TABLE IF NOT EXISTS lan_transfers (
    id          TEXT PRIMARY KEY,
    peer_id     TEXT NOT NULL,
    direction   TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    status      TEXT NOT NULL CHECK (
        status IN ('accepted', 'transferring', 'done', 'failed', 'rejected', 'waiting_confirm')
    ),
    items_json  TEXT NOT NULL,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    done_bytes  INTEGER NOT NULL DEFAULT 0,
    save_dir    TEXT,
    error_code  TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lan_transfers_peer
    ON lan_transfers(peer_id, created_at);

CREATE TABLE IF NOT EXISTS lan_outbox (
    id          TEXT PRIMARY KEY,
    peer_id     TEXT NOT NULL,
    payload     TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    next_try_at TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lan_outbox_next
    ON lan_outbox(peer_id, next_try_at);
