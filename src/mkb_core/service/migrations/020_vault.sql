-- 保险箱：口令元数据 + 目录/文件条目。
-- 内容以 <vault_root>/<stored_name>.bin 存储（12 字节 nonce 前缀 + AES-256-GCM
-- 密文）；每个条目一把随机数据密钥，数据密钥用口令派生主密钥 AES-GCM 包装，
-- 改密只重包装密钥，不必重加密全部文件。名称同样用数据密钥加密落库，
-- 未解锁时数据库里读不出任何目录名/文件名。
CREATE TABLE IF NOT EXISTS vault_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    kdf_salt TEXT NOT NULL,
    verifier_salt TEXT NOT NULL,
    verifier_hash TEXT NOT NULL,
    kdf_iterations INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vault_entries (
    id TEXT PRIMARY KEY,
    parent_id TEXT REFERENCES vault_entries(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('folder', 'file')),
    name_blob BLOB NOT NULL,
    name_nonce TEXT NOT NULL,
    wrapped_key BLOB NOT NULL,
    wrap_nonce TEXT NOT NULL,
    stored_name TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vault_entries_parent ON vault_entries(parent_id);
