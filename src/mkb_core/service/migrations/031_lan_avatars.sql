-- 局域网头像：本机头像（设置）与对端头像缓存（拉取后存这里）。
-- png 列存原始 PNG 字节（≤32KB，校验在写入侧）。

CREATE TABLE IF NOT EXISTS lan_avatars (
    device_id    TEXT PRIMARY KEY,
    version      INTEGER NOT NULL DEFAULT 0,
    png          BLOB,
    updated_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lan_avatars_version
    ON lan_avatars(version, updated_at);
